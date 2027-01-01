import React from 'react';
import { Alert, AlertTitle, Box, Button, Typography } from '@mui/material';
import WarningAmberIcon from '@mui/icons-material/WarningAmber';
import { describeProcessingIssues } from '@/utils/processingIssues';

/** A line for each problem, to go under a document's name in a list. */
export const ProcessingIssueLines = ({ issues }) => describeProcessingIssues(issues).map(({ kind, message }) => (
    <Typography
        key={kind}
        component="span"
        variant="body2"
        color="text.primary"
        sx={{ display: 'flex', gap: 0.5 }}
    >
        <WarningAmberIcon color="warning" fontSize="inherit" sx={{ mt: '0.2em' }} />
        <span>{message}</span>
    </Typography>
));

/** The same problems above a document being reviewed. */
export const ProcessingIssuesAlert = ({ issues, onResubmit, disabled }) => {
    const described = describeProcessingIssues(issues);
    if (described.length === 0) return null;
    return (
        <Alert
            severity="warning"
            sx={{ mb: 2, flexShrink: 0 }}
            // Re-submitting deletes the redactions, so it's only offered when it could help.
            action={described.some(({ canRetry }) => canRetry) && (
                <Button
                    color="inherit"
                    size="small"
                    variant="outlined"
                    onClick={onResubmit}
                    disabled={disabled}
                    sx={{ whiteSpace: 'nowrap' }}
                >
                    Re-submit
                </Button>
            )}
        >
            <AlertTitle>Check this document closely</AlertTitle>
            <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
                {described.map(({ kind, message }) => <li key={kind}>{message}</li>)}
            </Box>
        </Alert>
    );
};
