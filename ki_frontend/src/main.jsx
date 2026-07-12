import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'
import { createTheme, ThemeProvider, CssBaseline } from '@mui/material'
import { LanguageProvider } from './i18n/LanguageContext.jsx'

const theme = createTheme({
  palette: {
    mode: 'light',
    primary: {
      main: '#1E3A5F',
      light: '#2C5282',
      dark: '#14293F',
      contrastText: '#fff',
    },
    secondary: {
      main: '#78909C',
      light: '#A7C0CD',
      dark: '#55707A',
      contrastText: '#fff',
    },
    background: {
      default: '#F5F7F8',
      paper: '#FFFFFF',
    },
    text: {
      primary: '#263238',
      secondary: '#55707A',
    },
    divider: 'rgba(38, 50, 56, 0.09)',
  },
  shape: {
    borderRadius: 10,
  },
  typography: {
    fontFamily: [
      '"Segoe UI"',
      'Roboto',
      '"Helvetica Neue"',
      'Arial',
      'sans-serif',
      '"Apple Color Emoji"',
      '"Segoe UI Emoji"',
      '"Segoe UI Symbol"',
    ].join(','),
    h1: { fontSize: "3rem", fontWeight: 700, letterSpacing: '-0.02em' },
    h2: { fontSize: "1.85rem", fontWeight: 700, letterSpacing: '-0.01em' },
    h3: { fontSize: "1.5rem", fontWeight: 600 },
    h4: { fontSize: "1.25rem", fontWeight: 600 },
    h5: { fontSize: "1.1rem", fontWeight: 600 },
    h6: { fontSize: "1rem", fontWeight: 600 },
    subtitle1: { fontWeight: 500 },
    button: { textTransform: 'none', fontWeight: 600 },
  },
  components: {
    MuiAppBar: {
      styleOverrides: {
        root: {
          backgroundColor: '#1E3A5F',
          backgroundImage: 'linear-gradient(90deg, #14293F 0%, #1E3A5F 60%, #2C5282 100%)',
          boxShadow: '0 1px 3px rgba(20, 41, 63, 0.35)',
        },
      },
    },
    MuiButton: {
      styleOverrides: {
        root: {
          borderRadius: 8,
        },
        contained: {
          boxShadow: '0 2px 6px rgba(30, 58, 95, 0.25)',
          '&:hover': {
            boxShadow: '0 4px 10px rgba(30, 58, 95, 0.32)',
          },
        },
      },
    },
    MuiPaper: {
      styleOverrides: {
        root: {
          backgroundImage: 'none',
        },
        elevation1: {
          boxShadow: '0 1px 3px rgba(31, 41, 55, 0.08), 0 1px 2px rgba(31, 41, 55, 0.06)',
        },
      },
    },
    MuiCard: {
      styleOverrides: {
        root: {
          borderRadius: 12,
          boxShadow: '0 2px 8px rgba(31, 41, 55, 0.08)',
        },
      },
    },
    MuiChip: {
      styleOverrides: {
        root: {
          fontWeight: 500,
        },
      },
    },
    MuiTableCell: {
      styleOverrides: {
        head: {
          fontWeight: 700,
          backgroundColor: '#EEF2F4',
          color: '#263238',
        },
      },
    },
    MuiTabs: {
      styleOverrides: {
        indicator: {
          backgroundColor: '#1E3A5F',
          height: 3,
          borderRadius: '3px 3px 0 0',
        },
      },
    },
    MuiTab: {
      styleOverrides: {
        root: {
          textTransform: 'none',
          fontWeight: 600,
        },
      },
    },
  },
})

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <LanguageProvider>
        <App />
      </LanguageProvider>
    </ThemeProvider>
  </StrictMode>,
)
