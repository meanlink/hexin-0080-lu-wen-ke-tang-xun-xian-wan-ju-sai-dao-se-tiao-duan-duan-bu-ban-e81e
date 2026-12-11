import hashlib

from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

FIELDS=("longest_gap","light_fraction","contrast","edge_hops")

# 同一训练数据（含标签）的拟合结果在进程内复用：12 张版连续送检时只拟合一次，
# 后续任务仅做预测，保证批量送检到查齐备料数在 2 秒内。
_MODEL_CACHE={}
_CACHE_LIMIT=8


def encode(rows):
    return [[r[k] for k in FIELDS] for r in rows]


def _signature(history):
    digest=hashlib.sha1()
    for row in history:
        digest.update(repr([row[k] for k in FIELDS]).encode("utf-8"))
        digest.update(b"|" + str(bool(row["broken"])).encode("ascii") + b";")
    return digest.hexdigest()


def _build_model():
    return make_pipeline(
        StandardScaler(),LogisticRegression(penalty="elasticnet",solver="saga",l1_ratio=0.55,
                                             C=5,random_state=80,max_iter=2500),
    )


def fit(history,samples):
    key=(_signature(history),FIELDS,0.55,5,80,2500)
    model=_MODEL_CACHE.get(key)
    if model is None:
        model=_build_model()
        model.fit(encode(history),[r["broken"] for r in history])
        if len(_MODEL_CACHE)>=_CACHE_LIMIT:
            _MODEL_CACHE.clear()
        _MODEL_CACHE[key]=model
    output=model.predict_proba(encode(samples))[:,1]
    weights=model.named_steps["logisticregression"].coef_[0]
    return list(map(float,output)),dict(zip(FIELDS,map(float,weights),strict=True))
