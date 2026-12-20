def run():
    import pytest

    raise SystemExit(
        pytest.main(
            [
                "tests",
                "-q",
                "--log-file=experiments/pytest_detail.log",
                "-p",
                "no:cacheprovider",
                "--disable-warnings",
            ]
        )
    )
