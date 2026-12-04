from pathlib import Path

import altair as alt
import joblib
import numpy as np
import pandas as pd
import streamlit as st
import xgboost as xgb
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.model_selection import train_test_split

# Model and data files live next to this app (../models, ../data), wherever it is started from
ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models"
DATA_FILE = ROOT / "data" / "german_credit_data.csv"

CATEGORICAL = ["Sex", "Housing", "Saving accounts", "Checking account"]
FEATURES = ["Age", "Sex", "Job", "Housing", "Saving accounts", "Checking account", "Credit amount", "Duration"]
JOB_LEVELS = {
    0: "0 - Unskilled, non-resident",
    1: "1 - Unskilled, resident",
    2: "2 - Skilled",
    3: "3 - Highly skilled",
}
RISK_COLORS = alt.Scale(domain=["good", "bad"], range=["#2e9e5b", "#d1495b"])

# Test accuracy of each tuned model (GridSearchCV, 5-fold) from notebook/Credit Risk.ipynb
MODEL_COMPARISON = pd.DataFrame(
    {
        "Model": ["Decision Tree", "Extra Trees", "Random Forest", "XGBoost (deployed)"],
        "Test accuracy": [0.6000, 0.6095, 0.6476, 0.6857],
    }
)

st.set_page_config(page_title="Credit Risk Prediction", page_icon="💳", layout="wide")


# ---------------------------------------------------------------------------
# Loading (once per server, not on every click)
# ---------------------------------------------------------------------------
@st.cache_resource
def load_artifacts():
    """The trained XGBoost model and the label encoders saved by the notebook."""
    model = joblib.load(MODELS_DIR / "best_model.pkl")
    encoders = {col: joblib.load(MODELS_DIR / f"{col}_encoder.pkl") for col in CATEGORICAL}
    target = joblib.load(MODELS_DIR / "target_encoder.pkl")
    return model, encoders, target


@st.cache_data
def load_data():
    """Raw dataset, and the cleaned version the model was trained on (rows with missing accounts dropped)."""
    raw = pd.read_csv(DATA_FILE).drop(columns="Unnamed: 0")
    clean = raw.dropna().reset_index(drop=True)
    return raw, clean


def encode(df: pd.DataFrame) -> pd.DataFrame:
    X = df[FEATURES].copy()
    for col, enc in encoders.items():
        X[col] = enc.transform(X[col])
    return X


@st.cache_data
def evaluate():
    """Re-create the notebook's held-out test set (80/20, stratified, seed 42) and score the saved model on it."""
    _, clean = load_data()
    X = encode(clean)
    y = pd.Series(target_encoder.transform(clean["Risk"]))
    _, X_test, _, y_test = train_test_split(X, y, test_size=0.2, stratify=y, random_state=42)
    pred = model.predict(X_test)
    proba = model.predict_proba(X_test)[:, GOOD]
    fpr, tpr, _ = roc_curve(y_test, proba, pos_label=GOOD)
    # Mean absolute SHAP value per feature over all applicants (XGBoost computes these exactly)
    contribs = model.get_booster().predict(xgb.DMatrix(X), pred_contribs=True)[:, :-1]
    return {
        "n_test": len(y_test),
        "accuracy": accuracy_score(y_test, pred),
        "precision": precision_score(y_test, pred, pos_label=GOOD),
        "recall": recall_score(y_test, pred, pos_label=GOOD),
        "f1": f1_score(y_test, pred, pos_label=GOOD),
        "auc": roc_auc_score(y_test, proba),
        "cm": confusion_matrix(y_test, pred, labels=[BAD, GOOD]),
        "roc": pd.DataFrame({"False positive rate": fpr, "True positive rate": tpr}),
        "impact": pd.DataFrame({"Feature": FEATURES, "Impact": np.abs(contribs).mean(axis=0)}),
    }


model, encoders, target_encoder = load_artifacts()
GOOD = int(target_encoder.transform(["good"])[0])
BAD = int(target_encoder.transform(["bad"])[0])
raw_df, clean_df = load_data()


def chart(c: alt.Chart) -> None:
    st.altair_chart(c, width="stretch")


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
st.title("Credit Risk Prediction APP")
st.write("Enter the applicant information to predict if the credit risk is good or bad")

tab_predict, tab_data, tab_model = st.tabs(["🔮 Predict", "📊 Data insights", "📈 Model performance"])

# ── Predict ────────────────────────────────────────────────────────────────
with tab_predict:
    form_col, result_col = st.columns([1, 1], gap="large")
    with form_col:
        c1, c2 = st.columns(2)
        with c1:
            age = st.number_input("Age", min_value=18, max_value=80, value=30)
            sex = st.selectbox("Sex", ["male", "female"])
            job = st.selectbox("Job", list(JOB_LEVELS), index=1, format_func=JOB_LEVELS.get)
            housing = st.selectbox("Housing", ["own", "rent", "free"])
        with c2:
            saving_accounts = st.selectbox("Saving accounts", ["little", "moderate", "rich", "quite rich"])
            checking_account = st.selectbox("Checking account", ["moderate", "little", "rich"])
            credit_amount = st.number_input("Credit amount", min_value=10, value=300, step=100)
            duration = st.number_input("Duration (months)", min_value=1, value=10)
        predict = st.button("Predict", type="primary")

    applicant = pd.DataFrame(
        {
            "Age": [age],
            "Sex": [sex],
            "Job": [job],
            "Housing": [housing],
            "Saving accounts": [saving_accounts],
            "Checking account": [checking_account],
            "Credit amount": [credit_amount],
            "Duration": [duration],
        }
    )
    input_df = encode(applicant)

    with result_col:
        if predict:
            pred = int(model.predict(input_df)[0])
            p_good = float(model.predict_proba(input_df)[0][GOOD])
            if pred == GOOD:
                st.success("The predicted Risk is : **GOOD**")
            else:
                st.error("The predicted Risk is : **BAD**")
            st.metric("Probability of good credit", f"{p_good:.0%}")
            st.progress(p_good)

            # Why: each feature's SHAP contribution (log-odds) for this applicant
            contribs = model.get_booster().predict(xgb.DMatrix(input_df), pred_contribs=True)[0][:-1]
            shown = applicant.iloc[0].to_dict()
            shown["Job"] = JOB_LEVELS[job]
            why = pd.DataFrame(
                {
                    "Feature": [f"{f} = {shown[f]}" for f in FEATURES],
                    "Contribution": contribs,
                }
            )
            why["Effect"] = np.where(why["Contribution"] >= 0, "towards GOOD", "towards BAD")
            st.subheader("Why this prediction")
            chart(
                alt.Chart(why)
                .mark_bar()
                .encode(
                    x=alt.X("Contribution:Q", title="Push on the prediction (log-odds)"),
                    y=alt.Y(
                        "Feature:N",
                        sort=alt.EncodingSortField("Contribution", op="sum", order="descending"),
                        title=None,
                        axis=alt.Axis(labelLimit=260, labelOverlap=False, labelFontSize=12),
                    ),
                    color=alt.Color(
                        "Effect:N",
                        scale=alt.Scale(domain=["towards GOOD", "towards BAD"], range=["#2e9e5b", "#d1495b"]),
                        legend=alt.Legend(orient="top", title=None),
                    ),
                    tooltip=["Feature", alt.Tooltip("Contribution:Q", format="+.3f")],
                )
                .properties(height=alt.Step(32))
            )
            st.caption("Green bars move this applicant towards GOOD, red bars towards BAD (SHAP values from the XGBoost model).")
        else:
            st.info("Fill in the applicant's details and press **Predict** to see the risk, its probability and which details drove it.")

# ── Data insights ──────────────────────────────────────────────────────────
with tab_data:
    n_raw, n_clean = len(raw_df), len(clean_df)
    good_share = (clean_df["Risk"] == "good").mean()
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Applicants in dataset", f"{n_raw:,}")
    m2.metric("Used for the model", f"{n_clean:,}", help="Rows with a missing saving or checking account were dropped")
    m3.metric("Good risk", f"{good_share:.0%}")
    m4.metric("Bad risk", f"{1 - good_share:.0%}")
    st.caption("Charts below use the 522 applicants the model was trained on, unless marked otherwise.")

    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Risk split")
        risk_counts = clean_df["Risk"].value_counts().rename_axis("Risk").reset_index(name="Applicants")
        chart(
            alt.Chart(risk_counts)
            .mark_arc(innerRadius=60)
            .encode(
                theta="Applicants:Q",
                color=alt.Color("Risk:N", scale=RISK_COLORS),
                tooltip=["Risk", "Applicants"],
            )
            .properties(height=260)
        )
    with right:
        st.subheader("Missing values (all 1,000 applicants)")
        missing = raw_df.isna().sum().loc[lambda s: s > 0].rename_axis("Column").reset_index(name="Missing")
        chart(
            alt.Chart(missing)
            .mark_bar(color="#8c8c8c")
            .encode(x="Missing:Q", y=alt.Y("Column:N", title=None), tooltip=["Column", "Missing"])
            .properties(height=260)
        )

    st.subheader("Numbers by risk")
    num_col = st.radio("Feature", ["Credit amount", "Duration", "Age"], horizontal=True, key="num_feature")
    left, right = st.columns(2, gap="large")
    with left:
        chart(
            alt.Chart(clean_df)
            .mark_boxplot(size=50)
            .encode(
                x=alt.X("Risk:N", title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y(f"{num_col}:Q"),
                color=alt.Color("Risk:N", scale=RISK_COLORS, legend=None),
            )
            .properties(height=320)
        )
    with right:
        chart(
            alt.Chart(clean_df)
            .mark_bar(opacity=0.75)
            .encode(
                x=alt.X(f"{num_col}:Q", bin=alt.Bin(maxbins=20)),
                y=alt.Y("count():Q", title="Applicants", stack=None),
                color=alt.Color("Risk:N", scale=RISK_COLORS),
                tooltip=["Risk", alt.Tooltip("count():Q", title="Applicants")],
            )
            .properties(height=320)
        )
    avg = clean_df.groupby("Risk")[["Age", "Credit amount", "Duration"]].mean().round(1)
    st.caption(
        f"Bad-risk applicants borrow more on average ({avg.loc['bad', 'Credit amount']:,.0f} vs "
        f"{avg.loc['good', 'Credit amount']:,.0f}) for longer ({avg.loc['bad', 'Duration']:.0f} vs "
        f"{avg.loc['good', 'Duration']:.0f} months); age is similar in both groups."
    )

    st.subheader("Categories by risk")
    cat_col = st.selectbox(
        "Feature", ["Checking account", "Saving accounts", "Housing", "Job", "Sex", "Purpose"], key="cat_feature"
    )
    cat_df = clean_df.assign(Job=clean_df["Job"].map(JOB_LEVELS))
    left, right = st.columns(2, gap="large")
    with left:
        chart(
            alt.Chart(cat_df)
            .mark_bar()
            .encode(
                y=alt.Y(f"{cat_col}:N", sort="-x", title=None, axis=alt.Axis(labelOverlap=False, labelLimit=200)),
                x=alt.X("count():Q", title="Applicants"),
                color=alt.Color("Risk:N", scale=RISK_COLORS),
                tooltip=[cat_col, "Risk", alt.Tooltip("count():Q", title="Applicants")],
            )
            .properties(height=300, title="Applicants")
        )
    with right:
        bad_rate = (
            cat_df.groupby(cat_col)["Risk"]
            .apply(lambda s: (s == "bad").mean())
            .rename("Bad rate")
            .reset_index()
        )
        chart(
            alt.Chart(bad_rate)
            .mark_bar(color="#d1495b")
            .encode(
                y=alt.Y(f"{cat_col}:N", sort="-x", title=None, axis=alt.Axis(labelOverlap=False, labelLimit=200)),
                x=alt.X("Bad rate:Q", axis=alt.Axis(format="%"), title="Share of bad risk"),
                tooltip=[cat_col, alt.Tooltip("Bad rate:Q", format=".0%")],
            )
            .properties(height=300, title="Share of bad risk in each group")
        )

    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Credit amount vs duration")
        chart(
            alt.Chart(clean_df)
            .mark_circle(opacity=0.6)
            .encode(
                x=alt.X("Duration:Q", title="Duration (months)"),
                y="Credit amount:Q",
                color=alt.Color("Risk:N", scale=RISK_COLORS),
                size=alt.Size("Age:Q", scale=alt.Scale(range=[15, 150], zero=False)),
                tooltip=["Age", "Sex", "Purpose", "Credit amount", "Duration", "Risk"],
            )
            .properties(height=340)
        )
    with right:
        st.subheader("Average credit amount by job")
        by_job = cat_df.groupby("Job")["Credit amount"].mean().round(0).reset_index()
        chart(
            alt.Chart(by_job)
            .mark_bar(color="#4c78a8")
            .encode(
                x=alt.X("Job:N", title=None, axis=alt.Axis(labelAngle=0, labelLimit=120)),
                y=alt.Y("Credit amount:Q", title="Average credit amount"),
                tooltip=["Job", alt.Tooltip("Credit amount:Q", format=",.0f")],
            )
            .properties(height=340)
        )

# ── Model performance ──────────────────────────────────────────────────────
with tab_model:
    ev = evaluate()
    st.caption(
        f"Scored live on the notebook's held-out test set ({ev['n_test']} applicants, 20%, stratified). "
        "'Positive' = good risk."
    )
    m = st.columns(5)
    m[0].metric("Accuracy", f"{ev['accuracy']:.1%}")
    m[1].metric("Precision", f"{ev['precision']:.1%}")
    m[2].metric("Recall", f"{ev['recall']:.1%}")
    m[3].metric("F1 score", f"{ev['f1']:.1%}")
    m[4].metric("ROC-AUC", f"{ev['auc']:.3f}")

    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Confusion matrix")
        labels = ["bad", "good"]
        cm = pd.DataFrame(
            [
                {"Actual": labels[i], "Predicted": labels[j], "Applicants": int(ev["cm"][i, j])}
                for i in range(2)
                for j in range(2)
            ]
        )
        base = alt.Chart(cm).encode(
            x=alt.X("Predicted:N", axis=alt.Axis(labelAngle=0)),
            y=alt.Y("Actual:N"),
        )
        chart(
            (
                base.mark_rect().encode(
                    color=alt.Color("Applicants:Q", scale=alt.Scale(scheme="blues"), legend=None)
                )
                + base.mark_text(fontSize=22, fontWeight="bold").encode(
                    text="Applicants:Q",
                    color=alt.condition(alt.datum.Applicants > 30, alt.value("white"), alt.value("black")),
                )
            ).properties(height=320)
        )
    with right:
        st.subheader("ROC curve")
        diagonal = pd.DataFrame({"False positive rate": [0, 1], "True positive rate": [0, 1]})
        chart(
            (
                alt.Chart(ev["roc"])
                .mark_line(color="#4c78a8", strokeWidth=3, interpolate="step-after")
                .encode(x="False positive rate:Q", y="True positive rate:Q")
                + alt.Chart(diagonal).mark_line(color="#8c8c8c", strokeDash=[6, 4]).encode(
                    x="False positive rate:Q", y="True positive rate:Q"
                )
            ).properties(height=320, title=f"AUC = {ev['auc']:.3f}")
        )

    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("What drives the model")
        chart(
            alt.Chart(ev["impact"])
            .mark_bar(color="#4c78a8")
            .encode(
                x=alt.X("Impact:Q", title="Average impact on the prediction (mean |SHAP|, log-odds)"),
                y=alt.Y("Feature:N", sort="-x", title=None, axis=alt.Axis(labelOverlap=False, labelLimit=200)),
                tooltip=["Feature", alt.Tooltip("Impact:Q", format=".3f")],
            )
            .properties(height=320)
        )
    with right:
        st.subheader("Models compared")
        bars = alt.Chart(MODEL_COMPARISON).encode(
            x=alt.X("Test accuracy:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 0.8])),
            y=alt.Y("Model:N", sort="-x", title=None, axis=alt.Axis(labelOverlap=False, labelLimit=200)),
            tooltip=["Model", alt.Tooltip("Test accuracy:Q", format=".1%")],
        )
        chart(
            (
                bars.mark_bar().encode(
                    color=alt.condition(
                        alt.datum.Model == "XGBoost (deployed)", alt.value("#2e9e5b"), alt.value("#9fb4c7")
                    )
                )
                + bars.mark_text(align="left", dx=6, fontSize=13).encode(text=alt.Text("Test accuracy:Q", format=".1%"))
            ).properties(height=320)
        )
        params = model.get_params()
        st.caption(
            "Tuned with GridSearchCV (5-fold) in the notebook. Deployed XGBoost: "
            f"{params['n_estimators']} trees, max depth {params['max_depth']}, learning rate {params['learning_rate']}, "
            f"subsample {params['subsample']}, column sample {params['colsample_bytree']}."
        )

st.caption(
    "XGBoost model trained on the German Credit dataset (522 applicants with complete account data). "
    "For demonstration only, not a lending decision."
)
