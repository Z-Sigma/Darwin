import sqlite3
import json
import os
from datetime import datetime

def generate_report(db_path="darwin.db", output_path="search_summary.md"):
    if not os.path.exists(db_path):
        print(f"Error: Database {db_path} not found.")
        return

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # 1. Basic Stats
    cursor.execute("SELECT COUNT(*) FROM variants")
    total_mutations = cursor.fetchone()[0]

    cursor.execute("SELECT fitness FROM variants WHERE operator = 'SEED' LIMIT 1")
    seed_fitness_row = cursor.fetchone()
    seed_fitness = seed_fitness_row[0] if seed_fitness_row else 0.0

    cursor.execute("SELECT id, operator, fitness, timestamp FROM variants ORDER BY fitness DESC LIMIT 1")
    best_variant = cursor.fetchone()

    # 2. Operator Stats
    cursor.execute("SELECT operator, COUNT(*), AVG(fitness), MAX(fitness) FROM variants GROUP BY operator")
    operator_stats = cursor.fetchall()

    # 3. Generate Markdown
    report = [
        "# DARWIN Search Summary",
        f"*Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*",
        "",
        "## Overall Performance",
        f"- **Total Mutations Explored**: {total_mutations}",
        f"- **Baseline (Seed) Fitness**: {seed_fitness:.4f}",
        f"- **Best Fitness Achieved**: {best_variant[2]:.4f} (by `{best_variant[1]}`)",
        f"- **Total Improvement**: {((best_variant[2] - seed_fitness) / seed_fitness * 100 if seed_fitness > 0 else 0):.2f}%",
        "",
        "## Operator Effectiveness",
        "| Operator | Count | Avg Fitness | Max Fitness |",
        "| :--- | :--- | :--- | :--- |"
    ]

    for op in operator_stats:
        report.append(f"| {op[0]} | {op[1]} | {op[2]:.4f} | {op[3]:.4f} |")

    report.append("\n## Top 5 Variants")
    report.append("| Rank | Variant ID | Operator | Fitness | Timestamp |")
    report.append("| :--- | :--- | :--- | :--- | :--- |")

    cursor.execute("SELECT id, operator, fitness, timestamp FROM variants ORDER BY fitness DESC LIMIT 5")
    top_5 = cursor.fetchall()
    for i, v in enumerate(top_5):
        report.append(f"| {i+1} | `{v[0][:8]}...` | {v[1]} | {v[2]:.4f} | {v[3]} |")

    with open(output_path, "w") as f:
        f.write("\n".join(report))

    print(f"Report generated successfully at: {output_path}")
    conn.close()

if __name__ == "__main__":
    generate_report()
