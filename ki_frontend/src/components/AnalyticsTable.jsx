import React from 'react';
import {
  Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Paper, Typography
} from '@mui/material';

export const AnalyticsTables = ({ analytics }) => {
  return (
    <>
      <Typography variant="h6" gutterBottom>Activity Frequencies</Typography>
      <TableContainer component={Paper} sx={{ mb: 4 }}>
        <Table>
          <TableHead>
            <TableRow>
              <TableCell>Activity</TableCell>
              <TableCell>Frequency</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {Object.entries(analytics.activities).map(([activity, freq]) => (
              <TableRow key={activity}>
                <TableCell>{activity}</TableCell>
                <TableCell>{freq}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>

      <Typography variant="h6" gutterBottom>Dependencies</Typography>
      <TableContainer component={Paper} sx={{ mb: 4 }}>
        <Table>
          <TableHead>
            <TableRow>
              <TableCell>From</TableCell>
              <TableCell>To</TableCell>
              <TableCell>Dependency Strength</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {analytics.dependencies.map((dep, index) => (
              <TableRow key={index}>
                <TableCell>{dep.source}</TableCell>
                <TableCell>{dep.target}</TableCell>
                <TableCell>{dep.frequency.toFixed(2)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>

      <Typography variant="h6" gutterBottom>Loops Detected</Typography>
      <TableContainer component={Paper}>
        <Table>
          <TableHead>
            <TableRow>
              <TableCell>Activity</TableCell>
              <TableCell>Loop Count</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {analytics.loops.map((loop, index) => (
              <TableRow key={index}>
                <TableCell>{loop.activity}</TableCell>
                <TableCell>{loop.count}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
    </>
  );
};
