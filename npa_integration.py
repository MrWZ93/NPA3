"""Probe the public interface without initializing the GUI or user settings."""
import argparse
import json

from core.result_events import capabilities


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["capabilities"])
    parser.parse_args()
    print(json.dumps(capabilities()))
