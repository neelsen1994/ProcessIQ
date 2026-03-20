import * as React from 'react';
import dayjs from "dayjs";
import { DemoContainer } from '@mui/x-date-pickers/internals/demo';
import { LocalizationProvider } from '@mui/x-date-pickers/LocalizationProvider';
import { AdapterDayjs } from '@mui/x-date-pickers/AdapterDayjs';
import { DatePicker } from '@mui/x-date-pickers/DatePicker';

export default function DatePickerValue({myLabel = "Date", filters, setFilters}) {
  return (
    <LocalizationProvider dateAdapter={AdapterDayjs}>
      <DemoContainer components={['DatePicker', 'DatePicker']} sx={{ margin: 0, padding: 0, overflow: "visible" }}>
        <DatePicker
          value={filters.startDate ? dayjs(filters.startDate) : null}  // Set initial value
          onChange={(newValue) => {
            setFilters({ ...filters, startDate: newValue ? newValue.format("YYYY-MM-DD") : "" });
          }} 
          label={myLabel} 
          slotProps={{ textField: { size: "small", sx: { margin: 0, padding: 0 }  } }} 
        />
      </DemoContainer>
    </LocalizationProvider>
  );
}