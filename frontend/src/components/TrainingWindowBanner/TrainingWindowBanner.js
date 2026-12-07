"use client"

import React from 'react';
import { Alert } from '@mui/material';
import useSWR from 'swr';
import { getTrainingWindow } from '@/services/trainingService';

// Tells every user on the case page why new documents aren't starting:
// processing is held while a training run is live. Checked once on load,
// then polled only while open, so it goes away when the run ends.
export const TrainingWindowBanner = ({ pollInterval = 10000 }) => {
    const { data } = useSWR('/training-window', getTrainingWindow, {
        refreshInterval: (latest) => (latest?.is_open ? pollInterval : 0),
        // Not worth an error toast: without it the page just shows no banner.
        onError: (error) => console.error('Failed to check the training window:', error),
    });

    if (!data?.is_open) return null;

    return (
        <Alert severity="info">
            Training is in progress. New documents will be processed when it finishes.
        </Alert>
    );
};
