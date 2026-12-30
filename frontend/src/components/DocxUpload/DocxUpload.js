"use client"

import React, { useState, useRef } from 'react';
import { Alert, Box, Button, Typography } from '@mui/material';
import CloudUploadIcon from '@mui/icons-material/CloudUpload';
import toast from 'react-hot-toast';
import { resolveErrorMessage } from '@/api/apiError';

/**
 * A drop target and file picker that sends each Word file chosen to
 * `uploadFile`, then calls `onUpload` if any of them were accepted. One
 * refused file doesn't stop the others.
 */
export const DocxUpload = ({ uploadFile, onUpload }) => {
    const [isDragging, setIsDragging] = useState(false);
    // Kept on the page rather than in a toast, so the reason for each refused
    // file can still be read after a large upload.
    const [refused, setRefused] = useState([]);
    const fileInputRef = useRef(null);

    const uploadFiles = async (files) => {
        setRefused([]);
        const toastId = toast.loading(`Uploading ${files.length} document(s)...`);
        const results = await Promise.allSettled(files.map(file => uploadFile(file)));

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

    const handleFilesSelected = (files) => {
        if (!files || files.length === 0) return;

        const docxFiles = Array.from(files).filter(file => file.name.toLowerCase().endsWith('.docx'));

        if (docxFiles.length === 0) {
            toast.error("No .docx files selected. Only .docx files are supported.");
            return;
        }

        if (docxFiles.length < files.length) {
            toast.error("Some selected files were not .docx and have been ignored.", { duration: 4000 });
        }

        uploadFiles(docxFiles);
    };

    const handleDragEvents = (e) => {
        e.preventDefault();
        e.stopPropagation();
    };

    const handleDrop = (e) => {
        handleDragEvents(e);
        setIsDragging(false);
        handleFilesSelected(e.dataTransfer.files);
    };

    const handleInputChange = (e) => {
        handleFilesSelected(e.target.files);
        // So choosing the same file again, once corrected, counts as a change.
        e.target.value = '';
    };

    return (
        <>
            <Button
                fullWidth
                sx={{
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                    p: 4,
                    mb: 2,
                    textTransform: 'none',
                    color: 'text.primary',
                    fontWeight: 'normal',
                    border: `2px dashed ${isDragging ? 'primary.main' : 'grey.400'}`,
                    borderRadius: 2,
                    backgroundColor: isDragging ? 'action.hover' : 'transparent',
                    transition: 'background-color 0.2s, border-color 0.2s',
                    '&:hover': {
                        backgroundColor: 'action.hover',
                    },
                }}
                onDragEnter={(e) => { handleDragEvents(e); setIsDragging(true); }}
                onDragOver={handleDragEvents}
                onDragLeave={(e) => { handleDragEvents(e); setIsDragging(false); }}
                onDrop={handleDrop}
                onClick={() => fileInputRef.current?.click()}
            >
                <input
                    ref={fileInputRef}
                    type="file"
                    hidden
                    accept=".docx"
                    multiple
                    onChange={handleInputChange}
                />
                <Box sx={{ pointerEvents: 'none', textAlign: 'center' }}>
                    <CloudUploadIcon sx={{ fontSize: 48, color: 'grey.500', mb: 1 }} />
                    <Typography variant="h6">
                        Drag & drop .docx files here
                    </Typography>
                    <Typography color="text.secondary">
                        or click to select files
                    </Typography>
                </Box>
            </Button>
            {refused.map(({ name, reason }, i) => (
                <Alert key={`${name}-${i}`} severity="error" sx={{ mb: 1 }}>
                    <strong>{name}</strong>: {reason}
                </Alert>
            ))}
        </>
    );
};
