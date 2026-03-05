from fastapi import FastAPI, Form
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from datetime import datetime
from loguru import logger
import pm4py as pm
import pandas as pd
from typing import Dict, List, Optional
from pm4py.objects.conversion.log import converter as log_converter
from pm4py.algo.discovery.heuristics import algorithm as heuristics_miner
from pm4py.visualization.heuristics_net import visualizer as hn_visualizer
from fastapi.responses import FileResponse, JSONResponse
import tempfile
import statistics
import re
import base64
import psycopg2

app = FastAPI()

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Loguru basic configuration
logger.add("logs/debug_analytics.log", rotation="1 MB", retention="7 days", level="DEBUG")
#logger.add("logs/debug.log", format="{time} | {level} | {message}", level="DEBUG")
logger.info("Logging for analytics is configured!")

class ProcessInsightsRequest(BaseModel):
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    start_activity: Optional[str] = None
    end_activity: Optional[str] = None
    output_format: str = Form("png")
    vis_type: str = Form("hnet")

# PostgreSQL connection details
host = "141.79.232.130"
port = 5433
user = "postgres"
password = "postgres"
database = "ai_database"

# Connect to PostgreSQL server and select the database
conn = psycopg2.connect(
    host=host,
    port=port,
    user=user,
    password=password,
    dbname=database
)

# Function to load a table into a Pandas DataFrame
def load_table_to_dataframe(table_name):
    try:
        # Query to select all data from the table
        query = f"SELECT * FROM {table_name}"
        
        # Use Pandas to execute the query and load the data into a DataFrame
        df = pd.read_sql(query, conn)
        
        return df
    except Exception as e:
        print(f"Error loading table '{table_name}': {e}")
        return None

def calculate_performance_metrics(log):
    """Calculate performance metrics compatible with PM4Py 2.7"""
    # Get case durations
    #case_durations = pm.stats.get_all_case_durations(log)
    #print("CASEEEEE DURRRRRRRRRRRRRRRRRRRRRRRRR", len(case_durations))
    #avg_duration = statistics.mean(case_durations) if case_durations else 0   # in seconds
    #avg_duration /= 3600
    #print("AVG CASE DUR +++++++++++++++++++", avg_duration) 
    #print("No of cases +++++++++++++++++++", len(log))    
    #print("ALL CASE DUR +++++++++++++++++++", case_durations) 


    # Get activity durations (fixed approach)
    activity_durations = {}
    pid_dict = {}
    case_duration_dict = {}
    activities = pm.get_event_attribute_values(log, 'concept:name')
    #cnt = 0

    print("ACT freq_",activities)

    # New timestamp-based duration calculation
    for case in log:
        #cnt += 1
        #print("CASSSSSSSSSSEE ID-----------", case[0]['project_id'])
        casedur = (case[len(case) - 1]['time:timestamp'] - case[0]['time:timestamp']).total_seconds() 
        case_duration_dict[str(case[0]['project_id'])] = casedur
        for i in range(len(case) - 1):
            current_act = case[i]['concept:name']
            current_pid = case[i]['project_id']
            next_time = case[i+1]['time:timestamp']
            current_time = case[i]['time:timestamp']
            duration = (next_time - current_time).total_seconds() / 3600  # hours
            
            if current_act not in activity_durations:
                activity_durations[current_act] = []
            activity_durations[current_act].append(duration)

            if current_act not in pid_dict:
                pid_dict[current_act] = []
            pid_dict[current_act].append(current_pid)
    #srt_dur = dict(sorted(case_duration_dict.items(), key=lambda item: item[1]))
    #print("Case DURATIONS DETAIL_________", srt_dur)
    #print("Case CNTTTTTT_________", cnt)
    
    # Calculate averages
    avg_activity_durations = {
        act: statistics.mean(durs) if durs else 0
        for act, durs in activity_durations.items()
    }
    print("AVG ACT Durations  ------", avg_activity_durations)

    
    avg_duration = statistics.mean(case_duration_dict.values()) if case_duration_dict.values() else 0   # in seconds
    avg_duration /= 3600
    print("AVG CASE DURATION   ------", avg_duration)
    return {
        "average_case_duration": avg_duration,              # hours
        "activity_durations": avg_activity_durations,       # hours
        "activity_frequencies": {k: v for k, v in activities.items()},
        "total_cases": len(log)
    }

def find_bottlenecks(log, performance_metrics) -> List[Dict]:
    """Identify bottlenecks using modern PM4Py"""
    bottlenecks = []
    avg_duration = performance_metrics["average_case_duration"]
    activity_durations = performance_metrics["activity_durations"]
    
    if avg_duration <= 0:
        return []
    
    # Find activities with duration > 1.5x average
    for activity, duration in activity_durations.items():
        if duration > avg_duration * 1.5:
            impact = duration / avg_duration
            bottlenecks.append({
                "activity": activity,
                "duration_hours": round(duration, 2),
                "impact_factor": round(impact, 1),
                "frequency": performance_metrics["activity_frequencies"].get(activity, 0)
            })
    
    return sorted(bottlenecks, key=lambda x: x["duration_hours"], reverse=True)[:3]

def analyze_connections(heu_net) -> Dict:
    """Analyze strong and weak connections in PM4Py 2.7"""
    
    transitions = []
     
    for node in heu_net.nodes:
        print("NODE STRUCTURE----", heu_net.nodes[node])
        print("NODE Origin----", node)
        input_string=heu_net.nodes[node]
        pattern = r'{([^}]*)}'

        # Search for the pattern in the input string
        match = re.search(pattern, str(input_string))
        
        if match:
            # Extract the matched content
            content = match.group(1)
            
            # Split the content by commas to get key-value pairs
            pairs = content.split(', ')
            print("PAIRS___", pairs)
            # Extract the keys and convert them to a list
            keys = [pair.split(':')[0].strip() for pair in pairs]
            
            # Print the resulting list
            print("KEY STRUCTURE -----", keys)
        else:
            print("No match found.")
        for target_node in keys:
            transitions.append((node, target_node))
    
    connections = {
        "strong": [],  # dependency_strength >= 0.7
        "medium": [],  # 0.3 < dependency_strength < 0.7
        "weak": []     # dependency_strength <= 0.3
    }

    for source_node in heu_net.nodes:
        # Get the string representation of the node
        node_str = str(heu_net.nodes[source_node])
        
        # Extract connections part
        connections_str = node_str.split("connections:")[1].strip("{}()")
        print("CCCCCCCCCCC", connections_str)
        
        # Parse each connection
        for connection in connections_str.split(", "):
            if not connection:  # Skip empty
                continue
            
            target_node, values = connection.split(":[")
            target_node = target_node.strip()
            strength = float(values.split("]")[0])
            
            # Create connection entry
            conn_data = {
                "from": source_node,
                "to": target_node,
                "strength": round(strength, 4),
                "label": f"{source_node} → {target_node}"
            }
            
            # Categorize
            if strength >= 0.7:
                connections["strong"].append(conn_data)
            elif strength <= 0.3:
                connections["weak"].append(conn_data)
            else:
                connections["medium"].append(conn_data)
    
    # Sort each category by strength
    for category in connections.values():
        category.sort(key=lambda x: x["strength"], reverse=True)
    
    print("nectionssssss-------", connections)
    return connections

def find_loops(heu_net) -> List[Dict]:
    """Identify loops in PM4Py 2.7 heuristics net"""
    loops = []
    
    for node in heu_net.nodes:
        input_string=heu_net.nodes[node]
        pattern = r'{([^}]*)}'

        # Search for the pattern in the input string
        match = re.search(pattern, str(input_string))
        
        if match:
            # Extract the matched content
            content = match.group(1)
            
            # Split the content by commas to get key-value pairs
            pairs = content.split(', ')
            
            # Extract the keys and convert them to a list
            keys = [pair.split(':')[0].strip() for pair in pairs]
            val = [pair.split(':')[1].strip() for pair in pairs]
            mdict = dict(zip(keys, val))
            if node in keys:  # Self-loop exists
                str_strength = mdict[node]
                strength  = float(str_strength.strip("[]"))
                print("SELF LOOOPSSSS", strength)
                if strength > 0.2:
                    loops.append({
                        "activity": node,
                        "strength": round(strength, 4),
                        "label": f"Repeats {round(strength*100)}%"
                    })
    
    return sorted(loops, key=lambda x: x["strength"], reverse=True)

def load_and_filter_logs(request: ProcessInsightsRequest) -> pd.DataFrame:
    """Load and filter logs based on request parameters"""
    # Replace with your actual log loading code
    df_inv = pd.DataFrame()
    invoice = pd.DataFrame()
    df_paid = pd.DataFrame()
    df_project = pd.DataFrame()
    df_offer = pd.DataFrame()
    df_work = pd.DataFrame()
    for file in ['modul_invoice_important.csv', 'modul_invoice_paid_important.csv', 'modul_kostenkontrolle_buchungen_important.csv', 'modul_offer_important.csv', 'modul_project_important.csv']:
        file_path = f"static/{file}"
        if file == "modul_invoice_important.csv":
            df_inv = process_invoice_csv(file_path)
            invoice = pd.read_csv(file_path, sep=';')
        elif file == "modul_invoice_paid_important.csv":
            df_paid = process_paid_csv(file_path, invoice)
        elif file == "modul_project_important.csv":
            df_project = process_project_csv(file_path)                
        elif file == "modul_offer_important.csv":
            df_offer = process_offer_csv(file_path)  
        elif file == "modul_kostenkontrolle_buchungen_important.csv":
            df_work = process_work_csv(file_path)
    # Step 2: Combine processed logs
    event_log = pd.concat([df_offer, df_project, df_work, df_inv, df_paid], ignore_index=True)

    invalid_timestamps = event_log[event_log['timestamp'].isna()]
    if not invalid_timestamps.empty:
        print("Invalid timestamps found:")
        print(invalid_timestamps)
    else:
        print("No invalid TMSMPPPS")

    event_log = pm.format_dataframe(
            event_log, case_id="project_id", activity_key="activity", 
            timestamp_key="timestamp", timest_format="%Y-%m-%d %H:%M:%S%z"
        )
    
    # Apply date filter
    #if request.start_date and request.end_date:
    #    start_date = datetime.strptime(request.start_date, "%Y-%m-%d")
    #    end_date = datetime.strptime(request.end_date, "%Y-%m-%d")
    #    event_log = event_log[
    #        (event_log['time:timestamp'] >= start_date) & 
    #        (event_log['time:timestamp'] <= end_date)
    #    ]

    if request.start_date:
        print("START DATE SPECIFIED -**************************")
        start_date = datetime.strptime(request.start_date, "%Y-%m-%d %H:%M:%S%z")
        print("converted startdate format---", start_date)
        event_log = event_log[event_log['time:timestamp'] >= start_date]
    
    if request.end_date:
        print("END DATE SPECIFIED -**************************")
        end_date = datetime.strptime(request.end_date, "%Y-%m-%d %H:%M:%S%z")
        print("converted enddate format---", end_date)
        event_log = event_log[event_log['time:timestamp'] <= end_date]

    start_activities = pm.get_start_activities(event_log)
    end_activities = pm.get_end_activities(event_log)
    logger.debug(f"Start Activities: {start_activities}")
    logger.debug(f"End Activities: {end_activities}")
    #df_start = pm.filter_start_activities(event_log, ["offer create"])
    #df_end = pm.filter_end_activities(df_start, ["invoice paid"]) 
    
    # Apply activity filters
    if request.start_activity and request.start_activity.lower() != "all":
        print("START ACT SPECIFIED -**************************")
        df_start = pm.filter_start_activities(event_log, [request.start_activity])
    else:
        print("START ACT NOTTT SPECIFIED -**************************")
        df_start = pm.filter_start_activities(event_log, start_activities)
    
    if request.end_activity and request.end_activity.lower() != "all":
        print("END ACT SPECIFIED -**************************")
        df_end = pm.filter_end_activities(df_start, [request.end_activity])
    else:
        print("END ACT NOTT SPECIFIED -**************************")
        df_end = pm.filter_end_activities(df_start, end_activities)
    
    return df_end


@app.post("/get-process-insights/")
async def get_process_insights(request: ProcessInsightsRequest):
    # Load and filter event log (replace with your data loading logic)
    event_log = load_and_filter_logs(request)
    
    # Convert to PM4Py format
    #log1 = pm.convert_to_event_log(event_log)

    log = log_converter.apply(event_log, variant=log_converter.Variants.TO_EVENT_LOG)

    print("EVENT LOG-------------------------xxxxxxxxxxx", log)
    #print("LOG2-------------------------xxxxxxxxxxx", log2)
    #exit()
    # Apply Heuristics Miner
    #heu_net1 = pm.discover_heuristics_net(log, dependency_threshold=0.5)
    heu_net = heuristics_miner.apply_heu(log, parameters={heuristics_miner.Variants.CLASSIC.value.Parameters.DEPENDENCY_THRESH: 0.5})
    
    #if request.vis_type == "hnet":           
    #    gviz = hn_visualizer.apply(heu_net)
    #    with tempfile.NamedTemporaryFile(delete=False, suffix=f".{request.output_format}") as temp_file:
    #        hn_visualizer.save(gviz, temp_file.name)
    #        with open(temp_file.name, "rb") as f:
    #            img_base64 = base64.b64encode(f.read()).decode("utf-8")


    # Get performance metrics
    #performance_metrics = calculate_performance_metrics(log)
    
    # Generate insights
    insights = {
        "bottlenecks": find_bottlenecks(log, calculate_performance_metrics(log)),
        "connections": analyze_connections(heu_net),
        "loops": find_loops(heu_net),
        "performance_metrics": calculate_performance_metrics(log)
    }

    #insights = {
    #    "success": True,
    #    "insights": {
    #        "bottlenecks": find_bottlenecks(log, calculate_performance_metrics(log)),
    #        "connections": analyze_connections(heu_net),
    #        "loops": find_loops(heu_net),
    #        "performance_metrics": calculate_performance_metrics(log)
    #    }
    #}
    #return JSONResponse(content={
    #    "image_base64": img_base64,
    #    **insights
    #})
    return {"success": True, "insights": insights}



#def calculate_performance_metrics(log):
#    """Calculate performance metrics from event log"""
#    #case_durations = pm.statistics.traces.generic.log.case_statistics.get_all_case_durations(log)
#    #avg_duration = sum(case_durations) / len(case_durations)
#    #
#    #sojourn_time = pm.statistics.sojourn_time.log.get.get_sojourn_time(log)
#    #activities = pm.get_event_attribute_values(log, 'concept:name')
#    #
#    #return {
#    #    "average_case_duration": avg_duration,
#    #    "activity_durations": sojourn_time,
#    #    "activity_frequencies": {k: len(v) for k, v in activities.items()}
#    #}
#    
#    
#
#def find_bottlenecks(log, performance_metrics) -> List[Dict]:
#    #"""Identify bottlenecks in the process"""
#    #bottlenecks = []
#    #avg_duration = performance_metrics["average_case_duration"]
#    #
#    ## Find activities taking longer than average
#    #for activity, duration in performance_metrics["activity_durations"].items():
#    #    if duration > avg_duration * 1.5:  # 50% longer than average
#    #        bottlenecks.append({
#    #            "activity": activity,
#    #            "average_duration": duration,
#    #            "impact": f"Causes delays in {round(duration/avg_duration, 1)}x longer than average"
#    #        })
#    #
#    #return sorted(bottlenecks, key=lambda x: x["average_duration"], reverse=True)[:3]  # Top 3 bottlenecks
#
#    """Identify bottlenecks with percentile-based thresholds"""
#    bottlenecks = []
#    
#    # Get median duration as baseline (more robust than average)
#    durations = list(performance_metrics["activity_durations"].values())
#    median_duration = sorted(durations)[len(durations)//2] if durations else 0
#    
#    for activity, duration in performance_metrics["activity_durations"].items():
#        # Bottleneck if duration > 75th percentile and at least 2x median
#        if duration > median_duration * 2:
#            impact_ratio = duration / median_duration
#            bottlenecks.append({
#                "activity": activity,
#                "duration_hours": round(duration/3600, 1),  # Convert seconds to hours
#                "impact": f"{impact_ratio:.1f}x slower than median step",
#                "severity": "High" if impact_ratio > 3 else "Medium"
#            })
#    
#    return sorted(bottlenecks, key=lambda x: x["duration_hours"], reverse=True)[:5]  # Top 5    
#
#def analyze_connections(heu_net) -> Dict:
#    #"""Analyze strong and weak connections"""
#    #connections = {"strong": [], "weak": []}
#    #
#    #for node in heu_net.nodes:
#    #    for target, strength in heu_net.nodes[node].connections.items():
#    #        if strength[0] >= 0.7:  # Strong connection
#    #            connections["strong"].append({
#    #                "from": node,
#    #                "to": target,
#    #                "strength": strength[0],
#    #                "label": f"{node} → {target} (Strong)"
#    #            })
#    #        elif strength[0] <= 0.3:  # Weak connection
#    #            connections["weak"].append({
#    #                "from": node,
#    #                "to": target,
#    #                "strength": strength[0],
#    #                "label": f"{node} → {target} (Weak)"
#    #            })
#    #
#    #return connections
#
#    """Categorize connections with safe attribute access"""
#    connections = {"strong": [], "medium": [], "weak": []}
#    
#    if not hasattr(heu_net, 'nodes'):
#        return connections
#        
#    for node in heu_net.nodes:
#        if not hasattr(heu_net.nodes[node], 'connections'):
#            continue
#            
#        for target, strength in heu_net.nodes[node].connections.items():
#            # Handle both tuple and direct float strength values
#            strength_value = strength[0] if isinstance(strength, (list, tuple)) else strength
#            
#            connection = {
#                "from": str(node),
#                "to": str(target),
#                "strength": round(strength_value, 2),
#                "frequency": heu_net.dfg.get((node, target), 0)
#            }
#            
#            if strength_value >= 0.8:
#                connections["strong"].append(connection)
#            elif strength_value >= 0.5:
#                connections["medium"].append(connection)
#            else:
#                connections["weak"].append(connection)
#    
#    # Sort each category by frequency
#    for category in connections:
#        connections[category] = sorted(connections[category], 
#                                     key=lambda x: x["frequency"], 
#                                     reverse=True)[:10]  # Limit to top 10
#    return connections
#
#def find_loops(heu_net) -> List[Dict]:
#    #"""Identify unexpected loops in the process"""
#    #loops = []
#    #
#    #for node in heu_net.nodes:
#    #    if node in heu_net.nodes[node].connections:  # Self-loop exists
#    #        loop_strength = heu_net.nodes[node].connections[node][0]
#    #        if loop_strength > 0.2:  # Significant loop
#    #            loops.append({
#    #                "activity": node,
#    #                "frequency": loop_strength,
#    #                "label": f"{node} repeats {round(loop_strength*100)}% of cases"
#    #            })
#    #
#    #return sorted(loops, key=lambda x: x["frequency"], reverse=True)
#
#    """Identify loops with proper strength extraction"""
#    loops = []
#    
#    if not hasattr(heu_net, 'nodes'):
#        return loops
#    
#    for node in heu_net.nodes:
#        if not hasattr(heu_net.nodes[node], 'connections'):
#            continue
#            
#        # Check for self-loops
#        if node in heu_net.nodes[node].connections:
#            strength = heu_net.nodes[node].connections[node]
#            loop_strength = strength[0] if isinstance(strength, (list, tuple)) else strength
#            
#            if loop_strength > 0.1:  # Minimum threshold
#                loops.append({
#                    "activity": str(node),
#                    "frequency": round(float(loop_strength), 2),
#                    "occurrences": heu_net.dfg.get((node, node), 0),
#                    "label": f"Repeats in {round(loop_strength*100)}% of cases"
#                })
#    
#    # Sort by most frequent loops
#    loops.sort(key=lambda x: x["frequency"], reverse=True)
#    return loops

def process_invoice_csv(file_path: str) -> pd.DataFrame:
    """Processes the invoice CSV file and returns a DataFrame."""
    invoice = pd.read_csv(file_path, sep=';')    #, encoding='latin-1'
    df_inv = pd.DataFrame()
    df_inv['project_id']=invoice['project_id']
    df_inv['activity']='invoice create'
    invoice['invoice_date']=pd.to_datetime(invoice['invoice_date'])  
    invoice['invoice_date'] = invoice['invoice_date'].apply(lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0))    
    df_inv['timestamp'] = invoice['invoice_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_inv

def process_paid_csv(file_path: str, invoice: pd.DataFrame) -> pd.DataFrame:
    """Processes the Paid CSV file and returns a DataFrame."""
    paid = pd.read_csv(file_path, sep=';')     #, encoding='latin-1'
    # Merge the tables on 'invoice_id'
    paid = pd.merge(paid, invoice[['invoice_id', 'project_id']], on='invoice_id', how='left')
    df_paid = pd.DataFrame()
    
    df_paid['project_id']=paid['project_id']
    df_paid['activity'] = 'invoice paid'
    paid['paid_date']=pd.to_datetime(paid['paid_date'], errors='coerce')
    last_valid_date = None
    for i in range(len(paid)):
        if pd.isna(paid.loc[i, 'paid_date']):  # If the date is NaT (invalid or blank)
            if last_valid_date is not None:
                # Add one day to the last valid date
                paid.loc[i, 'paid_date'] = last_valid_date + pd.Timedelta(days=1)
            last_valid_date = paid.loc[i, 'paid_date']  # Update the last valid date
        else:
            # If date is valid, update the last_valid_date to current date
            last_valid_date = paid.loc[i, 'paid_date']    
    paid['paid_date'] = paid['paid_date'].apply(lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0))    
    # Step 3: Convert to the desired format '%Y-%m-%d %H:%M:%S%z'
    # Assuming you want to add UTC timezone (or modify based on your requirement)
    df_paid['timestamp'] = paid['paid_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_paid


def process_offer_csv(file_path: str) -> pd.DataFrame:
    """Processes the Offer CSV file and returns a DataFrame."""
    # read in all our data
    offer = pd.read_csv(file_path, sep=';')    #, encoding='latin-1'
    df_offer = pd.DataFrame()
    df_offer['project_id']=offer['project_id']
    df_offer['activity']='offer create'
    # Data Cleaning
    offer.loc[offer['offer_date']=='0022-10-13', 'offer_date'] = '2023-01-13' 
    # Feature Engineering
    offer['offer_date']=pd.to_datetime(offer['offer_date'], errors='coerce')
    offer['offer_date'] = offer['offer_date'].apply(lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0))
    df_offer['timestamp'] = offer['offer_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_offer

def process_project_csv(file_path: str) -> pd.DataFrame:
    """Processes the project CSV file and returns a DataFrame."""
    project = pd.read_csv(file_path, sep=';')    #, encoding='latin-1'
    df_project = pd.DataFrame()
    df_project['project_id']=project['project_id']
    df_project['activity']='project create'
    # Feature Engineering
    project['project_date']=pd.to_datetime(project['project_date'])
    project['project_date'] = project['project_date'].apply(lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0))
    # Step 3: Convert to the desired format '%Y-%m-%d %H:%M:%S%z'
    # Assuming you want to add UTC timezone (or modify based on your requirement)
    df_project['timestamp'] = project['project_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_project


def process_work_csv(file_path: str) -> pd.DataFrame:
    """Processes the Work CSV file and returns a DataFrame."""
    # read in all our data
    work = pd.read_csv(file_path, sep=';')     #, encoding='latin-1'
    df_work = pd.DataFrame()
    df_work['project_id']=work['projectid']
    df_work['activity']='Work in Progress'    
    # Feature Engineering
    work['datum']=pd.to_datetime(work['datum'])
    work['datum'] = work['datum'].apply(lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0))
    # Step 3: Convert to the desired format '%Y-%m-%d %H:%M:%S%z'
    # Assuming you want to add UTC timezone (or modify based on your requirement)
    df_work['timestamp'] = work['datum'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_work

def process_invoice_db(invoice: pd.DataFrame) -> pd.DataFrame:
    """Processes the invoice table and returns a DataFrame."""
    df_inv = pd.DataFrame()
    df_inv['project_id'] = invoice['project_id']
    df_inv['activity'] = 'invoice create'
    invoice['invoice_date'] = pd.to_datetime(invoice['invoice_date'])
    invoice['invoice_date'] = invoice['invoice_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_inv['timestamp'] = invoice['invoice_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_inv


def process_paid_db(paid: pd.DataFrame, invoice: pd.DataFrame) -> pd.DataFrame:
    """Processes the paid table and returns a DataFrame."""
    paid = pd.merge(paid, invoice[['invoice_id', 'project_id']], on='invoice_id', how='left')
    df_paid = pd.DataFrame()
    df_paid['project_id'] = paid['project_id']
    df_paid['activity'] = 'invoice paid'
    paid['paid_date'] = pd.to_datetime(paid['paid_date'], errors='coerce')
    last_valid_date = None
    for i in range(len(paid)):
        if pd.isna(paid.loc[i, 'paid_date']):  # If the date is NaT (invalid or blank)
            if last_valid_date is not None:
                # Add one day to the last valid date
                paid.loc[i, 'paid_date'] = last_valid_date + pd.Timedelta(days=1)
            last_valid_date = paid.loc[i, 'paid_date']  # Update the last valid date
        else:
            # If date is valid, update the last_valid_date to current date
            last_valid_date = paid.loc[i, 'paid_date'] 
    paid['paid_date'] = paid['paid_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_paid['timestamp'] = paid['paid_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_paid


def process_offer_db(offer: pd.DataFrame) -> pd.DataFrame:
    """Processes the offer table and returns a DataFrame."""
    df_offer = pd.DataFrame()
    df_offer['project_id'] = offer['project_id']
    df_offer['activity'] = 'offer create'
    # Data Cleaning
    offer.loc[offer['offer_date']=='0022-10-13', 'offer_date'] = '2023-01-13'
    offer['offer_date'] = pd.to_datetime(offer['offer_date'], errors='coerce')
    offer['offer_date'] = offer['offer_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_offer['timestamp'] = offer['offer_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_offer


def process_project_db(project: pd.DataFrame) -> pd.DataFrame:
    """Processes the project table and returns a DataFrame."""
    df_project = pd.DataFrame()
    df_project['project_id'] = project['project_id']
    df_project['activity'] = 'project create'
    project['project_date'] = pd.to_datetime(project['project_date'])
    project['project_date'] = project['project_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_project['timestamp'] = project['project_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_project


def process_work_db(work: pd.DataFrame) -> pd.DataFrame:
    """Processes the work table and returns a DataFrame."""
    df_work = pd.DataFrame()
    df_work['project_id'] = work['projectid']
    df_work['activity'] = 'Work in Progress'
    work['datum'] = pd.to_datetime(work['datum'])
    work['datum'] = work['datum'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_work['timestamp'] = work['datum'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_work






if __name__ == "__main__":
    import uvicorn
    #uvicorn.run(app, host="0.0.0.0", port=8005)
    df = load_table_to_dataframe('invoices')
    print(df.head())