######################################################################################################################################
# This script is used to do hueristics miner with PM4PY library. This script is specially for visualizations and mining process models
# linking the resources to the activities.
###################################################################################################################################### 
import pandas as pd
from loguru import logger
import mysql.connector
import os
os.environ["PM4PY_IGNORE_PARENT"] = "1"
import pm4py as pm
from pm4py.objects.conversion.log import converter as log_converter
from pm4py.algo.discovery.heuristics import algorithm as heuristics_miner
from pm4py.visualization.heuristics_net import visualizer as hn_visualizer
import networkx as nx
import matplotlib.pyplot as plt
import re

# Database connection details
host = "mysql_server"
user = "root"
password = "YourPassword"
database = "procmine"

# Connect to MySQL server and select the database
conn = mysql.connector.connect(
    host=host,
    user=user,
    password=password,
    database=database
)

def main():
    
    output_format = "png"
    logger.info("Starting demo process mining from MySQL database")
    # Fetch tables from the database
    df_inv = process_invoice_db(load_table_to_dataframe("modul_invoice_important"))
    invoice = load_table_to_dataframe("modul_invoice_important")
    df_paid = process_paid_db(load_table_to_dataframe("modul_invoice_paid_important"), invoice)
    df_project = process_project_db(load_table_to_dataframe("modul_project_important"))
    df_offer = process_offer_db(load_table_to_dataframe("modul_offer_important"))
    df_work = process_work_db(load_table_to_dataframe("modul_kostenkontrolle_buchungen_important"))

    # Combine processed logs into a single event log
    event_log = pd.concat([df_offer, df_project, df_work, df_inv, df_paid], ignore_index=True)

    event_log = pm.format_dataframe(
        event_log, case_id="project_id", activity_key="activity",
        timestamp_key="timestamp", timest_format="%Y-%m-%d %H:%M:%S%z"
    )

    # The mitarbeiter column remains in the DataFrame for querying and analysis
    logger.info(f"Columns in event log: {event_log.columns.tolist()}")
    logger.info(f"Sample resource data: {event_log['mitarbeiter'].head()}")

    # Filter the event log for start and end activities
    start_activities = ['angebot erstellen'] # pm.get_start_activities(event_log)
    end_activities = ['rechnung bezahlt']                    # pm.get_end_activities(event_log)
    logger.debug(f"Start Activities: {start_activities}")
    logger.debug(f"End Activities: {end_activities}")

    df_start = pm.filter_start_activities(event_log, start_activities)
        
    df_end = pm.filter_end_activities(df_start, end_activities)

    log = log_converter.apply(df_end)

    # Discover process model using Heuristics Miner
    heu_net = heuristics_miner.apply_heu(log, parameters={
        heuristics_miner.Variants.CLASSIC.value.Parameters.DEPENDENCY_THRESH: 0.5
    })

    # Generate visualization
    graph_path = f"heu_graph.{output_format}"
    gviz = hn_visualizer.apply(heu_net)
    hn_visualizer.save(gviz, graph_path)

    logger.info(f"Process graph generated at {graph_path}")
    # Additional analysis with resources
    analyze_resources(event_log)
    
    # Save the complete event log with resources for further analysis
    event_log.to_csv('complete_event_log_with_resources.csv', index=False)
    logger.info("Complete event log with resources saved to 'complete_event_log_with_resources.csv'")

def get_connection():
    try:
        conn.ping(reconnect=True, attempts=3, delay=2)
        return conn
    except Exception as e:
        logger.warning(f"Lost MySQL connection. Attempting reconnection... {e}")
        try:
            return mysql.connector.connect(
                host=host,
                user=user,
                password=password,
                database=database
            )
        except Exception as conn_error:
            logger.error(f"Failed to reconnect to MySQL: {conn_error}")
            return None

def load_table_to_dataframe(table_name):
    try:
        connection = get_connection()
        if not connection:
            raise Exception("MySQL Connection not available. Failed to connect to the database.")
        
        query = f"SELECT * FROM {table_name}"
        df = pd.read_sql(query, connection)
        return df
    except Exception as e:
        logger.error(f"Error loading table '{table_name}': {e}")
        return None
    
def analyze_resources(event_log):
    """Analyze resource information in the event log"""
    logger.info("=== RESOURCE ANALYSIS ===")
    
    # Get unique resources
    unique_resources = event_log['mitarbeiter'].unique()
    logger.info(f"Unique resources (mitarbeiter): {len(unique_resources)}")
    logger.info(f"Resources: {unique_resources}")
    
    # Resource frequency per activity
    resource_activity = event_log.groupby(['activity', 'mitarbeiter']).size().reset_index(name='count')
    logger.info("\nResource activity frequency:")
    logger.info(resource_activity)
    
    # Cases per resource
    cases_per_resource = event_log.groupby('mitarbeiter')['project_id'].nunique()
    logger.info("\nCases per resource:")
    logger.info(cases_per_resource)
    
    # Save resource information to CSV for further analysis
    resource_activity.to_csv('resource_activity_analysis.csv', index=False)
    logger.info("Resource analysis saved to 'resource_activity_analysis.csv'")

def process_invoice_db(invoice: pd.DataFrame) -> pd.DataFrame:
    """Processes the invoice table and returns a DataFrame."""
    df_inv = pd.DataFrame()
    df_inv['project_id'] = invoice['project_id']
    df_inv['activity'] = 'rechnung erstellen'
    invoice['invoice_date'] = pd.to_datetime(invoice['invoice_date'])
    invoice['invoice_date'] = invoice['invoice_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_inv['timestamp'] = invoice['invoice_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'

    # Add resource information if available
    if 'invoice_id' in invoice.columns:
        df_inv['mitarbeiter'] = invoice['invoice_id']
    else:
        print("XXXXXXXXXXXXXXXXXXXXXXXX bra DB bRAAAAAAAAAAAAAAAAAA")
        df_inv['mitarbeiter'] = 'unknown'

    return df_inv


def process_paid_db(paid: pd.DataFrame, invoice: pd.DataFrame) -> pd.DataFrame:
    """Processes the paid table and returns a DataFrame."""
    paid = pd.merge(paid, invoice[['invoice_id', 'project_id']], on='invoice_id', how='left')
    df_paid = pd.DataFrame()
    df_paid['project_id'] = paid['project_id']
    df_paid['activity'] = 'rechnung bezahlt'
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

    # Add resource information if available
    if 'paid_amount' in paid.columns:
        df_paid['mitarbeiter'] = paid['paid_amount']
    else:
        print("XXXXXXXXXXXXXXXXXXXXXXXX bra PAID bRAAAAAAAAAAAAAAAAAA")
        df_paid['mitarbeiter'] = 'unknown' 

    return df_paid


def process_offer_db(offer: pd.DataFrame) -> pd.DataFrame:
    """Processes the offer table and returns a DataFrame."""
    df_offer = pd.DataFrame()
    df_offer['project_id'] = offer['project_id']
    df_offer['activity'] = 'angebot erstellen'
    # Data Cleaning
    offer.loc[offer['offer_date']=='0022-10-13', 'offer_date'] = '2023-01-13'
    offer['offer_date'] = pd.to_datetime(offer['offer_date'], errors='coerce')
    offer['offer_date'] = offer['offer_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_offer['timestamp'] = offer['offer_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'

    # Add resource information if available
    if 'produkt' in offer.columns:
        df_offer['mitarbeiter'] = offer['produkt']
    else:
        print("XXXXXXXXXXXXXXXXXXXXXXXX bra OFFER bRAAAAAAAAAAAAAAAAAA")
        df_offer['mitarbeiter'] = 'unknown' 

    return df_offer


def process_project_db(project: pd.DataFrame) -> pd.DataFrame:
    """Processes the project table and returns a DataFrame."""
    df_project = pd.DataFrame()
    df_project['project_id'] = project['project_id']
    df_project['activity'] = 'projekt anlegen'
    project['project_date'] = pd.to_datetime(project['project_date'])
    project['project_date'] = project['project_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_project['timestamp'] = project['project_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'

    # Add resource information if available
    if 'project_name1' in project.columns:
        df_project['mitarbeiter'] = project['project_name1']
    else:
        print("XXXXXXXXXXXXXXXXXXXXXXXX bra Project bRAAAAAAAAAAAAAAAAAA")
        df_project['mitarbeiter'] = 'unknown'

    return df_project


#def process_work_db(work: pd.DataFrame) -> pd.DataFrame:
#    """Processes the work table and returns a DataFrame."""
#    df_work = pd.DataFrame()
#    df_work['project_id'] = work['projectid']
#    df_work['activity'] = 'in arbeit'
#    work['datum'] = pd.to_datetime(work['datum'])
#    work['datum'] = work['datum'].apply(
#        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
#        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
#    )
#    df_work['timestamp'] = work['datum'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
#    return df_work

def process_work_db(work: pd.DataFrame) -> pd.DataFrame:
    """Processes the work table and returns a DataFrame with start_work and end_work activities."""
    # Sort by project_id and datum to ensure chronological order
    work = work.sort_values(['projectid', 'datum'])
    
    # Group by project_id and get first and last work entries
    work_summary = work.groupby('projectid').agg({
        'datum': ['first', 'last'],
        'mitarbeiter': ['first', 'last']  # Get mitarbeiter for both start and end
    }).reset_index()
    
    # Flatten the column names
    work_summary.columns = ['project_id', 'start_date', 'end_date', 'start_mitarbeiter', 'end_mitarbeiter']
    print(work_summary.head())
    # Create DataFrames for start_work and end_work
    df_start_work = pd.DataFrame()
    df_start_work['project_id'] = work_summary['project_id']
    df_start_work['activity'] = 'start_work'
    work_summary['start_date'] = pd.to_datetime(work_summary['start_date'])
    work_summary['start_date'] = work_summary['start_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
    )
    df_start_work['timestamp'] = work_summary['start_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    df_start_work['mitarbeiter'] = work_summary['start_mitarbeiter']  # Add mitarbeiter column
    
    df_end_work = pd.DataFrame()
    df_end_work['project_id'] = work_summary['project_id']
    df_end_work['activity'] = 'end_work'
    work_summary['end_date'] = pd.to_datetime(work_summary['end_date'])
    work_summary['end_date'] = work_summary['end_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
    )
    df_end_work['timestamp'] = work_summary['end_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    df_end_work['mitarbeiter'] = work_summary['end_mitarbeiter']  # Add mitarbeiter column
    
    # Combine start and end work events
    df_work_combined = pd.concat([df_start_work, df_end_work], ignore_index=True)
    
    return df_work_combined


if __name__ == "__main__":
    main()




