import React from 'react';
import { Box, Chip, Typography } from '@mui/material';

// Skipped and stopped stay neutral: a quiet system skips scheduled runs every
// week, and a stop is the administrator's own doing.
export const TRAINING_RUN_STATUSES = {
    running: { label: 'Running', color: 'info' },
    succeeded: { label: 'Succeeded', color: 'success' },
    failed: { label: 'Failed', color: 'error' },
    abandoned: { label: 'Abandoned', color: 'error' },
    skipped: { label: 'Skipped', color: 'default' },
    stopped: { label: 'Stopped', color: 'default' },
};

export function trainingRunStatus(status) {
    return TRAINING_RUN_STATUSES[status] ?? { label: status, color: 'default' };
}

export const TrainingRunStatus = ({ status, error }) => {
    const { label, color } = trainingRunStatus(status);
    return (
        <Box>
            <Chip label={label} color={color} size="small" />
            {error && (
                <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 0.5, maxWidth: 320 }}>
                    {error}
                </Typography>
            )}
        </Box>
    );
};
