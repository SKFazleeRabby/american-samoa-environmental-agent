from ai_drought_agent.app.services.drought_service import DroughtService


def main() -> None:
    service = DroughtService()
    assert service.percent_of_normal(25, 50) == 50.0
    assert service.percent_of_normal(25, 0) is None
    assert service.percentile([10, 20, 20, 30], 20) == 75.0
    assert service.longest_dry_run([0.0, 0.3, 2.0, 0.1]) == 2
    assert service.longest_dry_run([0.0, 1.0, 0.3], threshold_mm=1.0) == 1
    assert service.longest_dry_run([]) == 0
    print("DroughtService smoke tests passed")


if __name__ == "__main__":
    main()
