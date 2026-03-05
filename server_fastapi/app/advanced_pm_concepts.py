from pm4py.objects.log.util import get_class_representation
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split
from pm4py.algo.decision_mining import algorithm as decision_mining

def predict_next_activity(log):
    """Predict next activity using ML"""
    # Convert log to feature matrix
    data, feature_names = get_class_representation.get_default_representation(log)
    
    # Prepare features (X) and targets (y)
    X = []
    y = []
    
    for case in log:
        for i in range(len(case) - 1):
            # Features: activity sequence so far
            features = [case[j]['concept:name'] for j in range(i + 1)]
            # Target: next activity
            target = case[i + 1]['concept:name']
            
            # Encode features (simplified - use proper encoding in production)
            feature_vector = [hash(act) % 1000 for act in features]  # Simple encoding
            # Pad feature vector to consistent length
            feature_vector = feature_vector + [0] * (10 - len(feature_vector))
            
            X.append(feature_vector[:10])  # Use first 10 features
            y.append(target)
    
    # Train classifier
    if len(X) > 0:
        X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2)
        clf = RandomForestClassifier(n_estimators=100)
        clf.fit(X_train, y_train)
        
        accuracy = clf.score(X_test, y_test)
        return {
            "model": clf,
            "accuracy": accuracy,
            "feature_names": feature_names
        }
    return None

def analyze_decision_points(log, heu_net):
    """Find and analyze decision points in the process"""
    try:
        # Get decision points from heuristic net
        decisions = []
        
        for node in heu_net.nodes:
            outgoing = heu_net.nodes[node].connections
            if len(outgoing) > 1:  # Decision point (multiple outgoing paths)
                decisions.append({
                    "decision_point": node,
                    "possible_paths": list(outgoing.keys()),
                    "path_probabilities": {target: strength[0] for target, strength in outgoing.items()}
                })
        
        return decisions
    except Exception as e:
        return {"error": str(e)}