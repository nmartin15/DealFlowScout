"""
Convenience script to start the DealFlow Scout dashboard.

Usage:
    python run_dashboard.py              # Production mode (serves built frontend)
    python run_dashboard.py --dev        # Dev mode (API only, use Vite for frontend)
    python run_dashboard.py --port 9000  # Custom port
"""
import argparse
import sys


def main():
    parser = argparse.ArgumentParser(description="Start DealFlow Scout Dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port (default: 8000)")
    parser.add_argument("--dev", action="store_true", help="Enable auto-reload for development")
    args = parser.parse_args()

    try:
        import uvicorn
    except ImportError:
        print("ERROR: uvicorn is not installed.")
        print("  pip install -r requirements-frontend.txt")
        sys.exit(1)

    print(f"Starting DealFlow Scout Dashboard on http://{args.host}:{args.port}")
    if args.dev:
        print("  Dev mode: API auto-reloads on code changes.")
        print("  Run frontend separately: cd frontend && npm run dev")
    else:
        print("  Serving built frontend from frontend/dist/")
        print("  (Run 'cd frontend && npm run build' first)")

    uvicorn.run(
        "api.server:app",
        host=args.host,
        port=args.port,
        reload=args.dev,
        reload_dirs=["api", "pipeline", "writers", "utils", "scrapers"] if args.dev else None,
    )


if __name__ == "__main__":
    main()
