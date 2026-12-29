"use client"

import React, { useState } from 'react';
import { Alert, Paper, Typography } from '@mui/material';
import toast from 'react-hot-toast';
import { DocxDropzone } from '@/components/DocxDropzone';
import { resolveErrorMessage } from '@/api/apiError';
import { uploadControlDoc } from '@/services/controlSetService';

export const ControlDocUpload = ({ onUpload }) => {
    // Kept on the page rather than in a toast, so the reason for each refused
    // file can still be read after a large upload.
    const [refused, setRefused] = useState([]);

    const handleFiles = async (files) => {
        setRefused([]);
        const toastId = toast.loading(`Uploading ${files.length} document(s)...`);
        const results = await Promise.allSettled(files.map(file => uploadControlDoc(file)));

        const failures = results.flatMap((result, i) => result.status === 'rejected'
            ? [{ name: files[i].name, reason: resolveErrorMessage(result.reason, 'Upload failed. Please try again.') }]
            : []);
        const uploaded = files.length - failures.length;

        setRefused(failures);
        if (failures.length === 0) {
            toast.success(`${uploaded} document(s) uploaded successfully.`, { id: toastId });
        } else {
            toast.error(`${failures.length} of ${files.length} document(s) not uploaded.`, { id: toastId });
        }
        if (uploaded > 0 && onUpload) onUpload();
    };

    return (
        <Paper sx={{ p: 3, mb: 4 }}>
            <Typography variant="h6" gutterBottom>Upload Control Documents (.docx)</Typography>
            <DocxDropzone onFiles={handleFiles} />
            {refused.map(({ name, reason }, i) => (
                <Alert key={`${name}-${i}`} severity="error" sx={{ mt: 1 }}>
                    <strong>{name}</strong>: {reason}
                </Alert>
            ))}
        </Paper>
    );
};
