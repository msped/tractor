"use client"

import React from 'react';
import { useRouter } from 'next/navigation';
import { Button, Typography, Paper } from '@mui/material';
import { DocxDropzone } from '@/components/DocxDropzone';
import { uploadTrainingDoc, runManualTraining } from '@/services/trainingService';
import toast from 'react-hot-toast';
import { toastError } from '@/api/toastError';

const documents = (n) => `${n} ${n === 1 ? 'document' : 'documents'}`;

// The button counts only new documents, but a run trains on every one, so
// say so where the decision is made.
function runScope(unprocessed, total) {
    if (unprocessed === 0) {
        return 'Upload at least one new document to train again. Each run uses every document below.';
    }
    const earlier = total - unprocessed;
    if (earlier <= 0) {
        return `Trains a new model on the ${documents(total)} below.`;
    }
    return `Trains a new model on all ${documents(total)} below: ${unprocessed} new and ${earlier} from earlier runs.`;
}

export const TrainingUpload = ({ onUpload, unprocessedDocsCount, totalDocsCount }) => {
    const router = useRouter();

    const handleFiles = async (docxFiles) => {
        const toastId = toast.loading(`Uploading ${docxFiles.length} document(s)...`);
        const uploadPromises = docxFiles.map(file => uploadTrainingDoc(file));

        try {
            await Promise.all(uploadPromises);
            toast.success(`${docxFiles.length} document(s) uploaded successfully.`, { id: toastId });
            if (onUpload) onUpload();
        } catch (error) {
            toastError(error, 'Upload failed. Please try again.', { id: toastId });
        }
    };

    const handleRunTraining = async () => {
        const toastId = toast.loading("Starting training process...");
        try {
            const response = await runManualTraining();
            toast.success(`Training started on ${response.documents} documents.`, { id: toastId });
            router.push('/model-management');
        } catch (error) {
            toastError(error, 'Failed to start training. Please try again.', { id: toastId });
        }
    };

    return (
        <Paper sx={{ p: 3, mb: 4 }}>
            <Typography variant="h6" gutterBottom>Upload Training Document (.docx)</Typography>
            <DocxDropzone onFiles={handleFiles} />

            <Button
                variant="contained"
                color="primary"
                onClick={handleRunTraining}
                disabled={unprocessedDocsCount === 0}
            >
                Run Training on {unprocessedDocsCount} Unprocessed Document(s)
            </Button>
            {totalDocsCount !== undefined && (
                <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                    {runScope(unprocessedDocsCount, totalDocsCount)}
                </Typography>
            )}
        </Paper>
    );
}
