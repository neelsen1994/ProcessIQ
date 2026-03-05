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
#logger.add("logs/debug_analytics.log", rotation="1 MB", retention="7 days", level="DEBUG")
#logger.add("logs/debug.log", format="{time} | {level} | {message}", level="DEBUG")
#logger.info("Logging for analytics is configured!")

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
        #query = f"SELECT * FROM {table_name}"
        if table_name == 'input_times':
            # Special query for the 'invoices' table to filter by company identifier
            query = f"SELECT i.*, pfl.project_number, prs.name \
                      FROM input_times i \
                      JOIN input_times_entity_meta_data_links iemdl \
                        ON i.id = iemdl.input_time_id \
                      JOIN entity_meta_data emd \
                        ON emd.id = iemdl.entity_meta_datum_id \
                      JOIN partner_entity_meta_data_entity_links pemdel \
                        ON pemdel.entity_meta_datum_id = emd.id \
                      JOIN partner_entity_meta_data pemd \
                        ON pemd.id = pemdel.partner_entity_meta_datum_id \
                      JOIN partner_entity_meta_data_meta_data_links pemdmdl \
                        ON pemdmdl.partner_entity_meta_datum_id = pemd.id  \
                      JOIN meta_data md \
                        ON md.id = pemdmdl.meta_datum_id \
                      JOIN input_times_project_links itpl \
                        ON itpl.input_time_id = i.id \
                      JOIN project_flows pfl \
                        ON pfl.id = itpl.project_flow_id \
                      JOIN input_times_personal_links itpsl \
                        ON itpsl.input_time_id = i.id \
                      JOIN  personals prs\
                        ON prs.id = itpsl.personal_id \
                      WHERE md.key = 'company_identifier' \
                        AND md.value::text = '\"BOHNERT\"';" #KONZ_SCHAFER BOHNERT
                    
            #query = f"SELECT i.* \
            #          FROM {table_name} i \
            #          JOIN {table_name}_entity_meta_data_links iemdl \
            #            ON i.id = iemdl.input_time_id \
            #          JOIN entity_meta_data emd \
            #            ON emd.id = iemdl.entity_meta_datum_id \
            #          JOIN partner_entity_meta_data_entity_links pemdel \
            #            ON pemdel.entity_meta_datum_id = emd.id \
            #          JOIN partner_entity_meta_data pemd \
            #            ON pemd.id = pemdel.partner_entity_meta_datum_id \
            #          JOIN partner_entity_meta_data_meta_data_links pemdmdl \
            #            ON pemdmdl.partner_entity_meta_datum_id = pemd.id    \
            #          JOIN meta_data md \
            #            ON md.id = pemdmdl.meta_datum_id \
            #          WHERE md.key = 'company_identifier' \
            #            AND md.value::text = '\"BOHNERT\"';"
        else:
            # General query for other tables
            query = f"SELECT i.* \
                      FROM {table_name} i \
                      JOIN {table_name}_entity_meta_data_links iemdl \
                        ON i.id = iemdl.project_flow_id \
                      JOIN entity_meta_data emd \
                        ON emd.id = iemdl.entity_meta_datum_id \
                      JOIN partner_entity_meta_data_entity_links pemdel \
                        ON pemdel.entity_meta_datum_id = emd.id \
                      JOIN partner_entity_meta_data pemd \
                        ON pemd.id = pemdel.partner_entity_meta_datum_id \
                      JOIN partner_entity_meta_data_meta_data_links pemdmdl \
                        ON pemdmdl.partner_entity_meta_datum_id = pemd.id    \
                      JOIN meta_data md \
                        ON md.id = pemdmdl.meta_datum_id \
                      WHERE md.key = 'company_identifier' \
                        AND md.value::text = '\"BOHNERT\"';" 

        # Use Pandas to execute the query and load the data into a DataFrame
        df = pd.read_sql(query, conn)
        
        return df
    except Exception as e:
        print(f"Error loading table '{table_name}': {e}")
        return None
    
def process_work_start(work: pd.DataFrame) -> pd.DataFrame:
    """Processes the work table and returns a DataFrame."""
    df_work = pd.DataFrame()
    df_work['project_id'] = work['project_number']
    df_work['activity'] = 'arbeit beginnen'
    df_work['resource'] = work['name']
    work['start_date'] = pd.to_datetime(work['start_date'])
    work['start_date'] = work['start_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_work['timestamp'] = work['start_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_work

def process_work_end(work: pd.DataFrame) -> pd.DataFrame:
    """Processes the work table and returns a DataFrame."""
    df_work = pd.DataFrame()
    df_work['project_id'] = work['project_number']
    df_work['activity'] = 'arbeit beenden'
    df_work['resource'] = work['name']
    work['end_date'] = pd.to_datetime(work['end_date'])
    work['end_date'] = work['end_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_work['timestamp'] = work['end_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_work

def process_project_db(project: pd.DataFrame) -> pd.DataFrame:
    """Processes the project table and returns a DataFrame."""
    df_project = pd.DataFrame()
    df_project['project_id'] = project['project_number']
    df_project['activity'] = 'projekt anlegen'
    project['project_date'] = pd.to_datetime(project['created_at'])
    project['project_date'] = project['project_date'].apply(
        lambda x: x if x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0)
        #lambda x: x if pd.notnull(x) and x.time() != pd.Timestamp.min.time() else x.replace(hour=0, minute=0, second=0) if pd.notnull(x) else pd.Timestamp.min
    )
    df_project['timestamp'] = project['project_date'].dt.strftime('%Y-%m-%d %H:%M:%S') + '+0000'
    return df_project
    

if __name__ == "__main__":
    
    #import uvicorn
    #uvicorn.run(app, host="0.0.0.0", port=8005)
    df_project = process_project_db(load_table_to_dataframe("project_flows"))
    df_work_start = process_work_start(load_table_to_dataframe("input_times"))
    df_work_end = process_work_end(load_table_to_dataframe("input_times"))

    # Combine processed logs into a single event log
    event_log = pd.concat([df_project, df_work_start, df_work_end], ignore_index=True)
    event_log = pm.format_dataframe(
        event_log, case_id="project_id", activity_key="activity",
        timestamp_key="timestamp", timest_format="%Y-%m-%d %H:%M:%S%z"
    )

    resource_counts = event_log['resource'].value_counts()
    print("Resource", resource_counts)
    employee_log = event_log[event_log['resource'] == 'Aleksandr Weihmann']
    print("Resource Event Log", employee_log)

    # List of all possible start activities and end activities
    start_activities = pm.get_start_activities(event_log)
    end_activities = pm.get_end_activities(event_log)

    # Filter the activities to include only those that are relevant for the user
    df_start = pm.filter_start_activities(event_log, start_activities)
    df_end = pm.filter_end_activities(df_start, end_activities)


    logger.debug(f"Start Activities: {start_activities}")
    logger.debug(f"End Activities: {end_activities}")
    logger.debug(f"Complete Event Log: {event_log}")
    unique_all = event_log["project_id"].nunique()
    logger.info(f"Number of unique project_id (processes) in the filtered log ALL: {unique_all}")

    log = log_converter.apply(df_end)

    heu_net = heuristics_miner.apply_heu(log, parameters={
            heuristics_miner.Variants.CLASSIC.value.Parameters.DEPENDENCY_THRESH: 0.5
        })

    gviz = hn_visualizer.apply(heu_net)
    hn_visualizer.save(gviz, "heuristics_net.png")

    print(df_work_end.head())