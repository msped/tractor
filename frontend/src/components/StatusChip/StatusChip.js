import React from 'react';
import { Box, Chip, IconButton, Tooltip } from '@mui/material';
import InfoOutlinedIcon from '@mui/icons-material/InfoOutlined';

/** A status, with an info button for the reason when there is one. */
export const StatusChip = ({ label, color = 'default', reason }) => (
    <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5 }}>
        <Chip label={label} color={color} size="small" />
        {reason && (
            // A tap shows the reason straight away, and doesn't also open
            // the row it sits in.
            <Tooltip title={reason} enterTouchDelay={0}>
                <IconButton
                    size="small"
                    aria-label={`Why: ${reason}`}
                    onClick={(event) => event.stopPropagation()}
                >
                    <InfoOutlinedIcon fontSize="small" />
                </IconButton>
            </Tooltip>
        )}
    </Box>
);
