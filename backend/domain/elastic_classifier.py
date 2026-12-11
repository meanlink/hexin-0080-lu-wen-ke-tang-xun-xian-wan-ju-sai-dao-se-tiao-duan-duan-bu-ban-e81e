from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

FIELDS=("longest_gap","light_fraction","contrast","edge_hops")


def encode(rows):
    return [[r[k] for k in FIELDS] for r in rows]


def fit(history,samples):
    model=make_pipeline(
        StandardScaler(),LogisticRegression(penalty="elasticnet",solver="saga",l1_ratio=0.55,
                                             C=5,random_state=80,max_iter=2500),
    )
    model.fit(encode(history),[r["broken"] for r in history])
    output=model.predict_proba(encode(samples))[:,1]
    weights=model.named_steps["logisticregression"].coef_[0]
    return list(map(float,output)),dict(zip(FIELDS,map(float,weights),strict=True))
