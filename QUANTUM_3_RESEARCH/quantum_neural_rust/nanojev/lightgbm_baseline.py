from lightgbm import LGBMClassifier


def fit(x, y):
    return LGBMClassifier(
        objective="multiclass",
        num_leaves=15,
        max_depth=4,
        learning_rate=0.03,
        n_estimators=200,
        min_child_samples=200,
        reg_lambda=5,
        random_state=4711,
        n_jobs=2,
        verbosity=-1,
    ).fit(x, y)
