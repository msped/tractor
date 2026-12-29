"use client"

import React from 'react';
import { Paper, Typography } from '@mui/material';
import { DocxUpload } from '@/components/DocxUpload';
import { uploadControlDoc } from '@/services/controlSetService';

export const ControlDocUpload = ({ onUpload }) => (
    <Paper sx={{ p: 3, mb: 4 }}>
        <Typography variant="h6" gutterBottom>Upload Control Documents (.docx)</Typography>
        <DocxUpload uploadFile={uploadControlDoc} onUpload={onUpload} />
    </Paper>
);
