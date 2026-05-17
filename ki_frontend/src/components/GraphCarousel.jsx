import React, { useState } from "react";
import { Box, IconButton, Typography, Drawer, Divider } from "@mui/material";
import { ArrowBackIos, ArrowForwardIos, Close } from "@mui/icons-material";
import markdownToHtml from "../utils/markdownToHtml"; // adjust path if needed

const GraphCarousel = ({ images }) => {
  const [currentIndex, setCurrentIndex] = useState(0);
  const [drawerOpen, setDrawerOpen] = useState(false);

  // 🧾 Hardcoded descriptions (use markdown)
  const descriptions = [
      `### Process Graphs  
  #### 1. Heuristics Miner

Heuristics Miner is a process discovery technique used in process mining to extract a model from event logs. It focuses on finding frequent patterns and dependencies between activities, even when real-life processes are noisy or incomplete.

#### 2. DFG (Directly-Follows Graph)

A Directly-Follows Graph shows which activity directly follows another in an event log. It is a simple and visual representation of process flows, where nodes represent activities and arrows show the order in which they occur. It helps in the exploratory analysis of processes.

#### 3. Process Tree

A Process Tree is a hierarchical model that represents a process using structured operators like sequence, choice, parallel, or loop. It is easy to interpret and always describes a sound and well-formed process.

#### 4. BPMN (Business Process Model and Notation)

BPMN is a standard visual modeling language used to represent business processes. It uses flowchart-like symbols (activities, gateways, events) to create a clear and shared understanding of how a process works.`,
      
      `### Average Waiting Time per Activity  
#### Description:
This bar chart presents the average waiting time for each activity across all process cases. It highlights which stages in the process tend to experience the longest delays before moving forward.

#### Insights:

- Activities such as “Angebot erstellen” and “Rechnung bezahlt” have the highest average waiting times.

- These steps represent critical bottlenecks that contribute most to process inefficiency.

- Delays here may be due to manual approvals, resource allocation issues, or coordination between departments.

- Addressing these bottlenecks will have a high impact on reducing total process time.`,
      
      `### Waiting Time vs Case Throughput (Scatter Plot) 
  #### Description:
This scatter plot compares average waiting time per case (x-axis) with total case throughput time (y-axis). Each dot represents a single process case.

#### Insights:

- A clear upward trend indicates that longer waiting times strongly correlate with longer total case durations.

- This means that idle time, rather than the work itself, is the main contributor to slow process completion.

- The correlation confirms that improving response times and reducing delays between activities can dramatically shorten end-to-end process time.

- Efforts to optimize activity handovers and approvals will have the highest return on performance improvement.`,

        `### Distribution of Waiting Times (Days) Across Activities
#### Description:
This histogram shows the overall spread of waiting times between activities in the business process. Each bar represents how many activities experienced a specific range of waiting days.

#### Insights:

- The majority of activities have relatively short waiting times.

- However, a noticeable tail extends toward very high waiting durations, indicating significant delays in some cases.

- These outliers suggest bottlenecks or idle periods in certain process steps.

- Reducing these long waits can substantially improve total process performance.`,
        `### Top 10 Most Frequent Transitions
#### Description:
This horizontal bar chart displays the ten most common transitions between activities, showing which paths occur most frequently in the process flow.

#### Insights:

- The most frequent transitions represent the core operational path of the process.

- Less frequent transitions may reflect exceptions, rework, or special handling cases.

- Identifying and analyzing low-frequency transitions helps to detect process deviations and standardize execution.

- Understanding these transitions can also guide automation or simplification efforts.`,
`### Case Throughput Time Distribution

#### Description:
This histogram illustrates the distribution of total case durations — how long each project or process instance takes from start to finish.

#### Insights:

- Most cases complete in a relatively short time (around a month), but some take much longer — up to several years.

- The large difference between median and maximum duration suggests high process variability.

- Long-duration cases are likely caused by extended waiting periods or repeated rework.

- Investigating these outlier cases can reveal structural inefficiencies and improvement opportunities.`

    ];

  if (!images || images.length === 0) {
    return (
      <Typography variant="body1" color="textSecondary">
        Es wurde kein Diagramm erstellt. Wenden Sie zur Visualisierung Filter an.
      </Typography>
    );
  }

  const nextImage = () => {
    setCurrentIndex((prev) => (prev + 1) % images.length);
    setDrawerOpen(false);
  };

  const prevImage = () => {
    setCurrentIndex((prev) => (prev - 1 + images.length) % images.length);
    setDrawerOpen(false);
  };

  // pick description for the current image (loop if more images)
  const description = descriptions[currentIndex % descriptions.length];

  const current = images[currentIndex];
  const imageSrc = current.data ? `data:image/png;base64,${current.data}` : current;
  // const description = current.desc || "Keine Beschreibung verfügbar.";

  return (
    <Box sx={{ position: "relative", width: "100%", flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
      {/* Scrollable image area */}
      <Box sx={{ flex: 1, minHeight: 0, overflowY: "auto", overflowX: "auto", display: "flex", justifyContent: "center", alignItems: "flex-start" }}>
        <img
          src={imageSrc}
          alt={`Process Graph ${currentIndex + 1}`}
          style={{ maxWidth: "100%", height: "auto", display: "block", cursor: "pointer" }}
          onClick={() => setDrawerOpen(true)}
        />
      </Box>

      {/* Arrows */}
      {images.length > 1 && (
        <>
          <IconButton
            onClick={prevImage}
            sx={{
              position: "absolute",
              top: "50%",
              left: 8,
              transform: "translateY(-50%)",
              backgroundColor: "rgba(255,255,255,0.7)",
            }}
          >
            <ArrowBackIos />
          </IconButton>
          <IconButton
            onClick={nextImage}
            sx={{
              position: "absolute",
              top: "50%",
              right: 8,
              transform: "translateY(-50%)",
              backgroundColor: "rgba(255,255,255,0.7)",
            }}
          >
            <ArrowForwardIos />
          </IconButton>
        </>
      )}

      {/* Counter */}
      <Typography
        variant="caption"
        sx={{
          position: "absolute",
          bottom: 8,
          right: "50%",
          transform: "translateX(50%)",
          backgroundColor: "rgba(0,0,0,0.5)",
          color: "white",
          px: 1.5,
          py: 0.3,
          borderRadius: 1,
        }}
      >
        {currentIndex + 1} / {images.length}
      </Typography>

      {/* Sidebar Drawer */}
      <Drawer
        anchor="right"
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        PaperProps={{
          sx: { width: { xs: "100%", sm: "450px" }, p: 3, backgroundColor: "#f9f9f9" },
        }}
      >
        <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <Typography variant="h6" fontWeight="bold">
            Beschreibung
          </Typography>
          <IconButton onClick={() => setDrawerOpen(false)}>
            <Close />
          </IconButton>
        </Box>

        <Divider sx={{ my: 2 }} />

        <Box
          sx={{
            overflowY: "auto",
            maxHeight: "calc(100vh - 100px)",
            lineHeight: 1.6,
            "& h1": { fontSize: "1.6rem", fontWeight: "bold", mt: 2, mb: 1 },
            "& h2": { fontSize: "1.3rem", fontWeight: "bold", mt: 2, mb: 1 },
            "& ul": { pl: 3, mb: 2 },
            "& li": { mb: 0.5 },
          }}
          dangerouslySetInnerHTML={{
            __html: markdownToHtml(description),
          }}
        />
      </Drawer>
    </Box>
  );
};

export default GraphCarousel;
