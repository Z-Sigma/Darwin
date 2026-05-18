import pandas as pd
import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score
import json
import os

def run_pipeline():
    # Load data (simulated for simplicity)
    data = {
        'Survived': [0, 1, 1, 1, 0, 0, 0, 0, 1, 1],
        'Pclass': [3, 1, 3, 1, 3, 3, 1, 3, 3, 2],
        'Sex': [0, 1, 1, 1, 0, 0, 0, 0, 1, 1], # 0: male, 1: female
        'Age': [22, 38, 26, 35, 35, 25, 54, 2, 27, 14],
        'Fare': [7.25, 71.28, 7.92, 53.1, 8.05, 8.45, 51.86, 21.07, 11.13, 30.07]
    }
    df = pd.DataFrame(data)
    
    X = df.drop('Survived', axis=1)
    y = df['Survived']
    
    # Random Split
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
    
    # Model (This is what DARWIN will mutate)
    n_estimators = 10
    model = RandomForestClassifier(n_estimators=n_estimators, random_state=42)
    model.fit(X_train, y_train)
    
    # Evaluate
    y_pred = model.predict(X_test)
    accuracy = accuracy_score(y_test, y_pred)
    
    # Save results for DARWIN
    results = {
        "accuracy": accuracy,
        "runtime": 0.1, # placeholder
        "passed_tests": 1,
        "total_tests": 1
    }
    
    with open("darwin_results.json", "w") as f:
        json.dump(results, f)
    
    print(f"Accuracy: {accuracy}")

if __name__ == "__main__":
    run_pipeline()
