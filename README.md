# DARWIN
### Dynamic Autonomous Recursive Workflow for Intelligent Engineering

DARWIN is an evolutionary search system that autonomously evolves codebases. It uses LLMs as stochastic mutation operators within a Quality-Diversity (MAP-Elites) search framework to discover high-performance, diverse solutions for any software task.

---

## 🚀 Quick Start (Universal Mode)

The simplest way to use DARWIN is the **Universal Mode**, where you only need a folder path and a Markdown specification file.

1.  **Configure API**: Set your `GROQ_API_KEY`, `ARCHITECT_MODEL`, and `MUTATION_MODEL` in a `.env` file. (DARWIN will interactively prompt you if these are missing).
2.  **Define Goal**: Create a `goal.md` file (see below).
3.  **Run**:
    ```bash
    python -m darwin.cli --path "./your-project" --spec "goal.md" --iterations 50
    ```

---

## 📝 The Markdown Spec (`goal.md`)

The `goal.md` file is how you talk to DARWIN. It has three mandatory sections:

### 1. `# Prompt`
The high-level instructions for the LLM. 
*   **Tip**: Use `{{CODE_CONTEXT}}` as a placeholder where DARWIN will inject your actual code.
*   *Example*: "Refactor the logic in {{CODE_CONTEXT}} to use vectorization instead of loops."

### 2. `# Fitness`
The scorecard for judging the code. List the metrics you care about and their relative weights (summing to 1.0).
*   *Example*:
    ```markdown
    - accuracy: 0.8
    - latency: 0.2
    ```

### 3. `# Command`
The shell command DARWIN should run to execute your code and produce results.
*   *Example*: `python train.py` or `pytest tests/`

---

## 📊 Fitness Config Parameters

DARWIN supports the following scorers out-of-the-box. You can use these keywords in your `# Fitness` section:

| Keyword | Scorer Type | What it measures | Expected Data in `darwin_results.json` |
| :--- | :--- | :--- | :--- |
| **`accuracy`** | ML Metric | Model Accuracy (0-1) | `"accuracy": float` |
| **`auc`** | ML Metric | Area Under Curve (0-1) | `"auc": float` |
| **`f1`** | ML Metric | F1 Score (0-1) | `"f1": float` |
| **`latency`** | Performance | Response time (ms) | `"latency_ms": int` |
| **`runtime`** | Performance | Total execution time | *Automatically measured* |
| **`memory`** | Resource | Peak RAM usage | *Automatically measured* |
| **`test`** | Correctness | % of tests passed | `"passed_tests": int, "total_tests": int` |
| **`coverage`** | Quality | Code coverage % | `"coverage": float` |

---

## 🛠️ Providing Feedback from your Code

To help DARWIN judge your code, your program should save its results to a file named `darwin_results.json` in its own folder before it finishes.

```python
import json

# Your logic here...
results = {
    "accuracy": 0.94,
    "latency_ms": 42,
    "passed_tests": 10,
    "total_tests": 10
}

with open("darwin_results.json", "w") as f:
    json.dump(results, f)
```

---

## 📈 Reporting & Cleanup

*   **Generate Summary**: Run `python darwin/utils/report.py` to see a detailed `search_summary.md` of the best versions found.
*   **Wipe Database**: Run `python darwin/utils/cleanup.py` to clear the search history and start fresh.

---

*DARWIN: Emergent intelligence through evolutionary pressure.*
