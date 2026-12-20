from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


def fit(x, y):
    return make_pipeline(
        StandardScaler(), LogisticRegression(C=1.0, max_iter=350, solver="lbfgs")
    ).fit(x, y)
