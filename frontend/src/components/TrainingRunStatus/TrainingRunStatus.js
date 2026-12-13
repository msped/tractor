import React from 'react';
import { Box, Chip, IconButton, Tooltip } from '@mui/material';
import InfoOutlinedIcon from '@mui/icons-material/InfoOutlined';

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
        <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5 }}>
            <Chip label={label} color={color} size="small" />
            {error && (
                // A tap shows the reason straight away, and doesn't also open
                // the row it sits in.
                <Tooltip title={error} enterTouchDelay={0}>
                    <IconButton
                        size="small"
                        aria-label={`Why: ${error}`}
                        onClick={(event) => event.stopPropagation()}
                    >
                        <InfoOutlinedIcon fontSize="small" />
                    </IconButton>
                </Tooltip>
            )}
        </Box>
    );
};
