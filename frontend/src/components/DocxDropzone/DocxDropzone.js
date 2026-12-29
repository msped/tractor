"use client"

import React, { useState, useRef } from 'react';
import { Box, Button, Typography } from '@mui/material';
import CloudUploadIcon from '@mui/icons-material/CloudUpload';
import toast from 'react-hot-toast';

/**
 * A drop target and file picker for Word files. Calls `onFiles` with the
 * .docx files chosen, and tells the user about any it left out.
 */
export const DocxDropzone = ({ onFiles }) => {
    const [isDragging, setIsDragging] = useState(false);
    const fileInputRef = useRef(null);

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

        onFiles(docxFiles);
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
    );
};
