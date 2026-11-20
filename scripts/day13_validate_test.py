from ai_drought_agent.app.validation.analysis_validator import AnalysisValidator


def main() -> None:
    validator = AnalysisValidator()
    assert validator.validate_rows([{"value": 3.0}])["valid"]
    assert not validator.validate_rows([])["valid"]
    assert not validator.validate_rows([{"value": float("nan")}])["valid"]
    assert not validator.validate_rows(
        [{"local_date": "2025-01-02", "value": 3}], end="2025-01-01",
    )["valid"]
    print("Validator tests passed")


if __name__ == "__main__":
    main()
