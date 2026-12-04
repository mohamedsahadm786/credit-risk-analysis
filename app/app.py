from pathlib import Path

import joblib
import pandas as pd
import streamlit as st

# Model files live in ../models next to this app, wherever the app is started from
MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
CATEGORICAL = ["Sex", "Housing", "Saving accounts", "Checking account"]
FEATURES = ["Age", "Sex", "Job", "Housing", "Saving accounts", "Checking account", "Credit amount", "Duration"]
JOB_LEVELS = {
    0: "0 - Unskilled, non-resident",
    1: "1 - Unskilled, resident",
    2: "2 - Skilled",
    3: "3 - Highly skilled",
}

st.set_page_config(page_title="Credit Risk Prediction", page_icon="💳", layout="centered")


@st.cache_resource
def load_artifacts():
    """Load the trained XGBoost model and label encoders once per server, not on every click."""
    model = joblib.load(MODELS_DIR / "best_model.pkl")
    encoders = {col: joblib.load(MODELS_DIR / f"{col}_encoder.pkl") for col in CATEGORICAL}
    target = joblib.load(MODELS_DIR / "target_encoder.pkl")
    return model, encoders, target


model, encoders, target_encoder = load_artifacts()
GOOD = int(target_encoder.transform(["good"])[0])

st.title("Credit Risk Prediction APP")
st.write("Enter the applicant information to predict if the credit risk is good or bad")

col1, col2 = st.columns(2)
with col1:
    age = st.number_input("Age", min_value=18, max_value=80, value=30)
    sex = st.selectbox("Sex", ["male", "female"])
    job = st.selectbox("Job", list(JOB_LEVELS), index=1, format_func=JOB_LEVELS.get)
    housing = st.selectbox("Housing", ["own", "rent", "free"])
with col2:
    saving_accounts = st.selectbox("Saving accounts", ["little", "moderate", "rich", "quite rich"])
    checking_account = st.selectbox("Checking account", ["moderate", "little", "rich"])
    credit_amount = st.number_input("Credit amount", min_value=10, value=300, step=100)
    duration = st.number_input("Duration (months)", min_value=1, value=10)

input_df = pd.DataFrame(
    {
        "Age": [age],
        "Sex": [encoders["Sex"].transform([sex])[0]],
        "Job": [job],
        "Housing": [encoders["Housing"].transform([housing])[0]],
        "Saving accounts": [encoders["Saving accounts"].transform([saving_accounts])[0]],
        "Checking account": [encoders["Checking account"].transform([checking_account])[0]],
        "Credit amount": [credit_amount],
        "Duration": [duration],
    }
)[FEATURES]

if st.button("Predict", type="primary"):
    pred = int(model.predict(input_df)[0])
    p_good = float(model.predict_proba(input_df)[0][GOOD])
    if pred == GOOD:
        st.success("The predicted Risk is : **GOOD**")
    else:
        st.error("The predicted Risk is : **BAD**")
    st.metric("Probability of good credit", f"{p_good:.0%}")
    st.progress(p_good)

st.caption(
    "XGBoost model trained on the German Credit dataset (522 applicants with complete account data). "
    "For demonstration only, not a lending decision."
)
