from core.window import enable_dpi_awareness
from ui.app import run_app


def main() -> None:
    enable_dpi_awareness()
    run_app()


if __name__ == "__main__":
    main()
