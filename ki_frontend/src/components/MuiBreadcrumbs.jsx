import * as React from 'react';
import Typography from '@mui/material/Typography';
import Breadcrumbs from '@mui/material/Breadcrumbs';
import Link from '@mui/material/Link';
import { useLanguage } from '../i18n/LanguageContext';

function handleClick(event) {
  event.preventDefault();
  console.info('You clicked a breadcrumb.');
}

export default function BasicBreadcrumbs() {
  const { t } = useLanguage();
  return (
    <div role="presentation" onClick={handleClick}>
      <Breadcrumbs aria-label="breadcrumb">
        <Link underline="hover" color="inherit" href="/">
          {t('home')}
        </Link>
        <Typography sx={{ color: 'text.primary' }}>{t('processMining')}</Typography>
      </Breadcrumbs>
    </div>
  );
}
