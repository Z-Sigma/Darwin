import sys
import os

# Add parent directory to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from darwin.interface.mutation_tracker import MutationTracker

def main():
    db_path = "darwin.db"
    if os.path.exists(db_path):
        tracker = MutationTracker(db_path)
        tracker.clear()
    else:
        print(f"No database found at {db_path}")

if __name__ == "__main__":
    main()
