import React, { useState } from "react";
import axios from "axios";
import Plot from "react-plotly.js";

const ProcessMiningDashboard = () => {
  const [filters, setFilters] = useState({
    startDate: "",
    endDate: "",
    startActivity: "All",
    endActivity: "All",
    outputFormat: "png",
    visType: "hnet",
  });

  const [graphUrl, setGraphUrl] = useState(""); // Stores the image URL
  const [logStats, setLogStats] = useState(null);

  const fetchProcessMiningData = async () => {
    try {
      const response = await axios.post("http://localhost:7000/pm-db-visualization", {
        start_date: filters.startDate || null,
        end_date: filters.endDate || null,
        start_activity: filters.startActivity === "All" ? null : filters.startActivity,
        end_activity: filters.endActivity === "All" ? null : filters.endActivity,
        output_format: filters.outputFormat,
        vis_type: filters.visType,
      },
      {
        responseType: "blob", // Critical: Fetch as binary data
      });
      // Convert the blob to a URL
      const imageUrl = URL.createObjectURL(response.data);
      setGraphUrl(imageUrl);

      // Optional: If your backend also sends log stats, extract them
      // (This assumes the backend sends JSON in a different endpoint)
      const statsResponse = await axios.get("http://<LINUX_SERVER_IP>:8000/log-stats");
      setLogStats(statsResponse.data);

    } catch (error) {
      console.error("Error fetching process mining data:", error);
    }
  };

  return (
    <div>
      <h1>Process Mining Dashboard</h1>
      
      {/* Filters */}
      <div>
        <label>Start Date:</label>
        <input
          type="date"
          value={filters.startDate}
          onChange={(e) => setFilters({ ...filters, startDate: e.target.value })}
        />

        <label>End Date:</label>
        <input
          type="date"
          value={filters.endDate}
          onChange={(e) => setFilters({ ...filters, endDate: e.target.value })}
        />

        <label>Start Activity:</label>
        <select
          value={filters.startActivity}
          onChange={(e) => setFilters({ ...filters, startActivity: e.target.value })}
        >
          <option value="All">All</option>
          <option value="offer create">Offer Create</option>
          <option value="project create">Project Create</option>
        </select>

        <label>End Activity:</label>
        <select
          value={filters.endActivity}
          onChange={(e) => setFilters({ ...filters, endActivity: e.target.value })}
        >
          <option value="All">All</option>
          <option value="invoice paid">Invoice Paid</option>
          <option value="Work in Progress">Work in Progress</option>
        </select>

        <label>Visualization Type:</label>
        <select
          value={filters.visType}
          onChange={(e) => setFilters({ ...filters, visType: e.target.value })}
        >
          <option value="hnet">Heuristics Net</option>
          <option value="dfg">DFG</option>
        </select>

        <button onClick={fetchProcessMiningData}>Apply Filters</button>
      </div>

      {/* Graph Display */}
      {graphUrl && (
        <div>
          <h2>Process Model</h2>
          <img 
            src={graphUrl} 
            alt="Process Mining Graph" 
            style={{ maxWidth: "100%", height: "auto" }}
          />
        </div>
      )}

      {/* Log Statistics (unchanged) */}
      {logStats && (
        <div>
          <h2>Log Statistics</h2>
          <pre>{JSON.stringify(logStats, null, 2)}</pre>
        </div>
      )}
    </div>
  );
};

export default ProcessMiningDashboard;