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
            query = f"SELECT i.* \
                      FROM {table_name} i \
                      JOIN {table_name}_entity_meta_data_links iemdl \
                        ON i.id = iemdl.input_time_id \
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

if __name__ == "__main__":
    df = load_table_to_dataframe('input_times')
    print(df.head())