"""Print recent experience-injection operational signals."""
import json
from core.learning.monitor import summarize

if __name__ == "__main__":
    print(json.dumps(summarize(), ensure_ascii=False, indent=2))
