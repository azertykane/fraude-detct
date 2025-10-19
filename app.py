# app.py
import os
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
import pandas as pd
import numpy as np
import joblib
from io import BytesIO
import math

from flask import Flask, render_template, request, redirect, url_for, session, flash
import mysql.connector
from werkzeug.security import generate_password_hash, check_password_hash
from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_mysqldb import MySQL
from io import BytesIO
from flask import send_file
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet



app = Flask(__name__)
app.secret_key = "secret_key_amelioree_2025"






app.secret_key = 'secret123'  # change-la pour la prod

# ----- Configuration DB -----
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': '',   # ton mot de passe MySQL si tu en as mis un
    'database': 'fraude_ia'
}

def get_db_connection():
    return mysql.connector.connect(**DB_CONFIG)

def save_analysis(user_id, filename, nb_transactions, nb_suspectes, verdict_summary):
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO analyses (user_id, filename, nb_transactions, nb_suspectes, verdict_summary)
            VALUES (%s, %s, %s, %s, %s)
        """, (user_id, filename, nb_transactions, nb_suspectes, verdict_summary))
        conn.commit()
        cur.close()
        conn.close()
    except Exception as e:
        print("Erreur sauvegarde analyse:", e)


# --- ACCUEIL ---
@app.route('/')
def accueil():
    return render_template('acceuil.html')


# --- REGISTER ---
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username').strip()
        password = request.form.get('password').strip()
        password_confirm = request.form.get('password_confirm').strip()

        if not username or not password:
            flash('Veuillez renseigner un nom d’utilisateur et un mot de passe.', 'danger')
            return redirect(url_for('register'))

        if password != password_confirm:
            flash('Les mots de passe ne correspondent pas.', 'danger')
            return redirect(url_for('register'))

        # Hacher le mot de passe
        password_hash = generate_password_hash(password)

        try:
            conn = get_db_connection()
            cur = conn.cursor()
            # vérifier si l'utilisateur existe déjà
            cur.execute("SELECT id FROM utilisateurs WHERE username = %s", (username,))
            if cur.fetchone():
                flash("Nom d'utilisateur déjà pris. Choisissez-en un autre.", 'warning')
                cur.close()
                conn.close()
                return redirect(url_for('register'))

            # insérer l'utilisateur
            cur.execute("INSERT INTO utilisateurs (username, password) VALUES (%s, %s)", (username, password_hash))
            conn.commit()
            cur.close()
            conn.close()

            flash("Inscription réussie ! Vous pouvez maintenant vous connecter.", 'success')
            return redirect(url_for('login'))

        except Exception as e:
            # pour debug : print(e) ou logger — ne pas exposer en prod
            flash("Erreur lors de l'inscription. Réessayez.", 'danger')
            return redirect(url_for('register'))

    return render_template('register.html')


# --- LOGIN ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username').strip()
        password = request.form.get('password').strip()

        conn = get_db_connection()
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT * FROM utilisateurs WHERE username = %s", (username,))
        user = cur.fetchone()
        cur.close()
        conn.close()

        if user and check_password_hash(user['password'], password):
            session['user'] = user['username']
            # flash('Connexion réussie ✅', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Identifiant ou mot de passe incorrect.', 'danger')
            return redirect(url_for('login'))

    return render_template('login.html')


# --- INDEX (après login) ---
@app.route('/index')
def index():
    if 'user' not in session:
        flash('Veuillez vous connecter d’abord.', 'warning')
        return redirect(url_for('login'))
    return render_template('index.html', user=session['user'])


# --- LOGOUT ---
@app.route('/logout')
def logout():
    session.pop('user', None)
    # flash('Déconnecté.', 'info')
    return redirect(url_for('accueil'))



# --- Charger le modèle RandomForest ---
MODEL_PATH = "rf_model.pkl"
if not os.path.exists(MODEL_PATH):
    raise FileNotFoundError("rf_model.pkl non trouvé dans le dossier du projet")
model = joblib.load(MODEL_PATH)

# --- Colonnes originales du CSV ---
EXPECTED_COLUMNS = [
    "Gender", "Age", "HouseTypeID", "ContactAvaliabilityID", "HomeCountry",
    "AccountNo", "CardExpiryDate", "TransactionAmount", "TransactionCountry",
    "LargePurchase", "ProductID", "CIF", "TransactionCurrencyCode", "PotentialFraud"
]

# --- Types et contraintes pour la validation ---
FIELD_TYPES = {
    "Gender": {"type": "int", "min": 0, "max": 1, "label": "Genre (0=Femme, 1=Homme)"},
    "Age": {"type": "int", "min": 8, "max": 100, "label": "Âge"},
    "HouseTypeID": {"type": "int", "min": 0, "max": 5, "label": "Type de logement"},
    "ContactAvaliabilityID": {"type": "int", "min": 0, "max": 3, "label": "Disponibilité contact"},
    "HomeCountry": {"type": "int", "min": 1, "max": 50, "label": "Pays d'origine"},
    "AccountNo": {"type": "int", "label": "Numéro de compte"},  # restrictions min/max supprimées
    "CardExpiryDate": {"type": "string", "label": "Date d'expiration (annee + mois collés)"},  # type string
    "TransactionAmount": {"type": "float", "min": 0.01, "max": 1000000, "label": "Montant de transaction"},
    "TransactionCountry": {"type": "int", "min": 1, "max": 50, "label": "Pays de transaction"},
    "LargePurchase": {"type": "int", "min": 0, "max": 1, "label": "Achat important (0=Non, 1=Oui)"},
    "ProductID": {"type": "int", "min": 1, "max": 20, "label": "ID Produit"},
    "CIF": {"type": "int", "label": "Code CIF"},  # restrictions min/max supprimées
    "TransactionCurrencyCode": {"type": "int", "min": 1, "max": 10, "label": "Code devise"}
}


# --- Prétraitement identique à l'entraînement ---
def preprocess_df(df):
    df = df.copy()

    expected_features = [
        "Gender", "Age", "HouseTypeID", "ContactAvaliabilityID", "HomeCountry",
        "AccountNo", "CardExpiryDate", "TransactionAmount", "TransactionCountry",
        "LargePurchase", "ProductID", "CIF", "TransactionCurrencyCode"
    ]

    # Ajout des colonnes manquantes
    for col in expected_features:
        if col not in df.columns:
            df[col] = 0

    # Garder l'ordre exact
    df = df[expected_features]

    # Conversion en numérique
    for col in df.columns:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)

    # Transformation log du montant
    if "TransactionAmount" in df.columns:
        df["TransactionAmount"] = np.log1p(df["TransactionAmount"])

    return df

# --- Validation des données manuelles ---
def validate_manual_input(data):
    errors = {}
    
    for field, value in data.items():
        if field == "PotentialFraud":
            continue
            
        if not value:
            errors[field] = "Ce champ est obligatoire"
            continue
            
        field_info = FIELD_TYPES.get(field, {})
        
        try:
            if field_info.get("type") == "int":
                int_value = int(value)
                if "min" in field_info and int_value < field_info["min"]:
                    errors[field] = f"Minimum {field_info['min']}"
                if "max" in field_info and int_value > field_info["max"]:
                    errors[field] = f"Maximum {field_info['max']}"
                    
            elif field_info.get("type") == "float":
                float_value = float(value)
                if "min" in field_info and float_value < field_info["min"]:
                    errors[field] = f"Minimum {field_info['min']}"
                if "max" in field_info and float_value > field_info["max"]:
                    errors[field] = f"Maximum {field_info['max']}"
                    
        except ValueError:
            errors[field] = f"Doit être un {field_info.get('type', 'nombre')}"
    
    return errors

# Stockage temporaire des résultats (en mémoire)
results_data = {}

# --- Routes principales ---
# @app.route("/")
# def index():



# @app.route('/login')
# def login():
#     return render_template('login.html')

@app.route("/upload", methods=["POST"])
def upload():
    if "file" not in request.files:
        flash("❌ Aucun fichier envoyé", "danger")
        return redirect(url_for("index"))
    
    file = request.files["file"]
    if file.filename == "":
        flash("❌ Aucun fichier sélectionné", "danger")
        return redirect(url_for("index"))

    try:
        df = pd.read_csv(file)
        
        # Vérifier les colonnes requises
        missing_cols = set(EXPECTED_COLUMNS) - set(df.columns)
        if missing_cols:
            flash(f"⚠️ Colonnes manquantes: {', '.join(missing_cols)}", "warning")
        
    except Exception as e:
        flash(f"❌ Erreur lecture CSV: {e}", "danger")
        return redirect(url_for("index"))

    # Faire les prédictions
    X = preprocess_df(df)
    preds = model.predict(X)
    
    # Stocker les prédictions séparément
    df_without_predictions = df.copy()
    predictions_dict = {i: int(pred) for i, pred in enumerate(preds)}

    # Stocker les résultats avec un ID unique
    import uuid
    results_id = str(uuid.uuid4())
    results_data[results_id] = {
        'df': df_without_predictions,
        'predictions': predictions_dict,
        'csv_data': df_without_predictions.to_csv(index=False),
        'total_rows': len(df),
        'fraud_count': int(preds.sum()),
        'normal_count': len(df) - int(preds.sum())
    }

    print(f" Prédictions stockées pour {len(df)} lignes, ID: {results_id}")
        # ✅Enregistrer l'analyse dans la base
    if 'user' in session:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT id FROM utilisateurs WHERE username = %s", (session['user'],))
        user = cur.fetchone()
        user_id = user[0] if user else None
        cur.close()
        conn.close()

        verdict = f"{int(preds.sum())} fraude(s) détectée(s) sur {len(df)} transactions."
        save_analysis(user_id, file.filename, len(df), int(preds.sum()), verdict)


    return redirect(url_for("results", results_id=results_id, page=1))

@app.route("/results")
def results():
    results_id = request.args.get('results_id')
    page = request.args.get('page', 1, type=int)
    only_fraud = request.args.get('only_fraud', 'false').lower() == 'true'

    if not results_id or results_id not in results_data:
        flash("Aucune donnée de résultat disponible", "danger")
        return redirect(url_for("index"))

    data = results_data[results_id]
    df = data['df']
    predictions = data['predictions']

    # Ajouter les prédictions comme colonne temporaire
    df_with_preds = df.copy()
    df_with_preds['Prediction'] = df_with_preds.index.map(predictions)

    if only_fraud:
        df_with_preds = df_with_preds[df_with_preds['Prediction'] == 1]

    total_rows = len(df_with_preds)
    per_page = 100
    total_pages = math.ceil(total_rows / per_page)
    start_idx = (page - 1) * per_page
    end_idx = start_idx + per_page

    current_page_data = df_with_preds.iloc[start_idx:end_idx]

    return render_template(
        "result.html",
        tables=[current_page_data.drop(columns=['Prediction']).to_html(classes="table table-striped table-hover", index=False)],
        csv_data=data['csv_data'],
        current_page=page,
        total_pages=total_pages,
        total_rows=total_rows,
        fraud_count=data['fraud_count'],
        normal_count=data['normal_count'],
        per_page=per_page,
        results_id=results_id,
        only_fraud=only_fraud
    )

# Route pour obtenir la prédiction d'une ligne spécifique
@app.route("/get_prediction/<results_id>/<int:row_index>")
def get_prediction(results_id, row_index):
    print(f"🔍 Demande de prédiction pour results_id: {results_id}, row_index: {row_index}")
    
    if results_id not in results_data:
        return jsonify({"error": "Résultats non trouvés"}), 404
    
    predictions = results_data[results_id]['predictions']
    
    if row_index not in predictions:
        return jsonify({"error": "Ligne non trouvée"}), 404
    
    prediction = predictions[row_index]
    
    return jsonify({
        "prediction": prediction,
        "message": "💥 FRAUDE DÉTECTÉE" if prediction == 1 else "✅ Transaction normale"
    })

@app.route("/predict_manual", methods=["POST"])
def predict_manual():
    form_data = {col: request.form.get(col, "") for col in EXPECTED_COLUMNS if col != "PotentialFraud"}
    
    # Validation
    errors = validate_manual_input(form_data)
    
    if errors:
        return render_template(
            "manual_input.html",
            errors=errors,
            form_data=form_data,
            field_types=FIELD_TYPES,
            expected_columns=EXPECTED_COLUMNS
        )
    
    # Prédiction
    row = pd.DataFrame([form_data])
    X = preprocess_df(row)
    pred = model.predict(X)[0]
    proba = model.predict_proba(X)[0].tolist() if hasattr(model, "predict_proba") else None
    
    result_color = "danger" if pred == 1 else "success"
    result_icon = "💥" if pred == 1 else "✅"
    result_text = "FRAUDE DÉTECTÉE" if pred == 1 else "Transaction normale"
    
        # ✅ Enregistrer l’analyse manuelle
    if 'user' in session:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT id FROM utilisateurs WHERE username = %s", (session['user'],))
        user = cur.fetchone()
        user_id = user[0] if user else None
        cur.close()
        conn.close()

        verdict = "FRAUDE détectée" if pred == 1 else "Transaction normale"
        save_analysis(user_id, "Saisie manuelle", 1, int(pred), verdict)


    return render_template(
        "manual_input.html",
        result={
            "prediction": int(pred), 
            "proba": proba,
            "color": result_color,
            "icon": result_icon,
            "text": result_text
        },
        form_data=form_data,
        field_types=FIELD_TYPES,
        expected_columns=EXPECTED_COLUMNS
    )

@app.route("/manual")
def manual():
    return render_template(
        "manual_input.html", 
        field_types=FIELD_TYPES,
        expected_columns=EXPECTED_COLUMNS
    )

from flask import render_template
from datetime import date
import mysql.connector

@app.route('/dashboard')
def dashboard():
    today = date.today()

    # Connexion à MySQL
    conn = mysql.connector.connect(
        host="localhost",
        user="root",
        password="",  # modifie avec ton vrai mot de passe
        database="fraude_ia"  # modifie avec ton vrai nom de base
    )
    cursor = conn.cursor()

    # Récupère les transactions d’aujourd’hui
    cursor.execute("""
        SELECT nb_transactions, nb_suspectes 
        FROM analyses 
        WHERE DATE(date_analyse) = %s
    """, (today,))
    rows = cursor.fetchall()

    total_transactions_today = sum(row[0] for row in rows)
    frauds_today = sum(row[1] for row in rows)

    fraud_rate_today = (
        (frauds_today / total_transactions_today) * 100
        if total_transactions_today > 0 else 0.0
    )

    dashboard_data = {
        "total_transactions_today": total_transactions_today,
        "frauds_today": frauds_today,
        "fraud_rate_today": fraud_rate_today,
        "avg_transaction_amount": 0.0,
        "trends": {
            "transactions": 0.0,
            "frauds": 0.0,
            "fraud_rate": 0.0,
            "avg_amount": 0.0
        },
        "recent_alerts": [],
        "normal_transactions_today": total_transactions_today - frauds_today,
        "suspicious_transactions_today": frauds_today,
        "pending_reviews": 0,
        "protected_users": 0,
        "charts": {
            "fraud_rate": {"labels": [], "data": []},
            "user_fraud": {"labels": [], "data": []},
            "transaction_types": {"labels": [], "data": []}
        }
    }

    conn.close()
    return render_template("dashboard.html", dashboard_data=dashboard_data)


@app.context_processor
def inject_user():
    return {'user': session.get('user')}

@app.route('/historique')
def historique():
    if 'user' not in session:
        flash("Veuillez vous connecter d'abord.", "warning")
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT a.*, u.username 
        FROM analyses a 
        JOIN utilisateurs u ON a.user_id = u.id 
        ORDER BY a.date_analyse DESC
    """)
    analyses = cur.fetchall()
    cur.close()
    conn.close()

    return render_template('historique.html', analyses=analyses)




@app.route('/download/<int:analysis_id>')
def download_analysis(analysis_id):
    if 'user' not in session:
        flash("Veuillez vous connecter d'abord.", "warning")
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT a.*, u.username 
        FROM analyses a 
        JOIN utilisateurs u ON a.user_id = u.id 
        WHERE a.id = %s
    """, (analysis_id,))
    analysis = cur.fetchone()
    cur.close()
    conn.close()

    if not analysis:
        flash("Analyse introuvable.", "danger")
        return redirect(url_for('historique'))

    # ✅ Créer un PDF en mémoire
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4)
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph("<b>Rapport d'analyse de fraude</b>", styles['Title']))
    story.append(Spacer(1, 20))

    story.append(Paragraph(f"Utilisateur : <b>{analysis['username']}</b>", styles['Normal']))
    story.append(Paragraph(f"Date : {analysis['date_analyse'].strftime('%d/%m/%Y %H:%M')}", styles['Normal']))
    story.append(Paragraph(f"Nom du fichier : {analysis['filename']}", styles['Normal']))
    story.append(Paragraph(f"Nombre de transactions : {analysis['nb_transactions']}", styles['Normal']))
    story.append(Paragraph(f"Fraudes détectées : {analysis['nb_suspectes']}", styles['Normal']))
    story.append(Paragraph(f"Verdict : {analysis['verdict_summary']}", styles['Normal']))

    doc.build(story)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"rapport_analyse_{analysis_id}.pdf",
        mimetype='application/pdf'
    )

@app.route('/analysis/<int:analysis_id>')
def analysis_details(analysis_id):
    analysis = Analysis.query.get_or_404(analysis_id)
    return render_template('analysis_details.html', analysis=analysis)


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)