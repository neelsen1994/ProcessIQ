<>
  <TextField
    label="Graph Type"
    value={filters.visType}
    onChange={(e) =>
      setFilters({ ...filters, visType: e.target.value })
    }
    size="small"
    select
  >
    <MenuItem value="hnet">Heuristics Nets</MenuItem>
    <MenuItem value="dfg">DFG</MenuItem>
    <MenuItem value="petri">Petri Nets</MenuItem>
  </TextField>




  <Typography variant="h6">📊 Bottlenecks (Slow Spots)</Typography>
  <Typography>"Invoice Approval" takes 3 days on average – twice as long as other steps.</Typography>
  <Typography>"Material Delivery" causes 40% of delays when waiting for supplier confirmation.</Typography>
  <Typography variant="h6" mt={2}>🔗 Strong vs. Weak Process Links</Typography>
  <Typography variant="subtitle1">✅ Strong Connections:</Typography>
  <ul>
    <li>"Design → Production" (90% of jobs follow this smoothly)</li>
    <li>"Quality Check → Delivery" (85% pass without rework)</li>
  </ul>
  <Typography variant="subtitle1">⚠️ Weak Connections:</Typography>
  <ul>
    <li>"Client Feedback → Design Update" (only 30% of feedback is implemented quickly)</li>
    <li>"Order Confirmation → Material Order" (50% of jobs get stuck here)</li>
  </ul>
  <Typography variant="h6" mt={2}>🔄 Unexpected Loops</Typography>
  <Typography>"Design Revisions" happen 3 times on average per job, adding 2 extra days.</Typography>
</>