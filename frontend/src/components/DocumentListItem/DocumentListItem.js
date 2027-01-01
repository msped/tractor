import React, { useEffect } from 'react';
import {
    Box,
    ListItem, 
    ListItemIcon, 
    ListItemText, 
    IconButton, 
    Button, 
    Stack, 
    Typography, 
    Chip,
    Tooltip,
    CircularProgress 
} from '@mui/material';
import ArticleIcon from '@mui/icons-material/Article';
import SubjectIcon from '@mui/icons-material/Subject';
import CloseIcon from '@mui/icons-material/Close';
import DeleteIcon from '@mui/icons-material/Delete';
import RefreshIcon from '@mui/icons-material/Refresh';
import HourglassEmptyIcon from '@mui/icons-material/HourglassEmpty';
import NextLink from 'next/link';
import { useSession } from "@/contexts/SessionContext";

import { ProcessingIssueLines } from '@/components/ProcessingIssues';
import { getDocument } from '@/services/documentService';
import { PROCESSING_ERROR_MESSAGES } from '@/utils/processingErrors';

const getStatusChipColor = (status) => {
    switch (status) {
        case 'Unprocessed':
            return 'default';
        case 'Waiting for training':
            return 'info';
        case 'Processing':
            return 'primary';
        case 'Ready for Review':
            return 'warning';
        case 'Completed':
            return 'success';
        case 'Error':
            return 'error';
        default:
            return 'default';
    }
};

// Statuses that change without the user doing anything, so are polled.
// A document held for training moves to Processing when the run ends.
const POLLED_STATUSES = ['Processing', 'Waiting for training'];

const getStatusChipIcon = (status) => {
    if (status === 'Processing') return <CircularProgress size={10} />;
    if (status === 'Waiting for training') return <HourglassEmptyIcon />;
    return undefined;
};

export const DocumentListItem = ({
    doc,
    caseId,
    onDelete,
    onResubmit,
    onCancelProcessing,
    handleDocumentUpdate,
    isCaseFinalised,
    canDelete = !isCaseFinalised,
    isUnderReview = false
}) => {

    const { session } = useSession();

    // Polls a document whose status will change by itself (processing, or
    // waiting for training). Once the status changes, it calls the parent's
    // update function and stops its own polling; the refreshed document
    // starts polling again if it is still in one of those statuses.
    useEffect(() => {
        if (!POLLED_STATUSES.includes(doc.status) || !session?.user) {
            return;
        }

        const intervalId = setInterval(async () => {
            try {
                const updatedDoc = await getDocument(doc.id);
                if (updatedDoc.status !== doc.status) {
                    clearInterval(intervalId);
                    handleDocumentUpdate();
                }
            } catch (error) {
                console.error('Failed to poll document status:', error);
                clearInterval(intervalId);
            }
        }, 5000);

        return () => clearInterval(intervalId);

    }, [doc.id, doc.status, handleDocumentUpdate, session?.user]);

    return (
        <ListItem
            secondaryAction={
                <Stack direction="row" spacing={1} alignItems="center">
                    {doc.status === 'Ready for Review' && (
                        <Button 
                            component={NextLink} 
                            href={`/cases/${caseId}/document/${doc.id}/review`} 
                            variant="contained" 
                            size="small"
                        >
                            Review
                        </Button>
                    )}
                    {doc.status === 'Completed' && (
                        <Button
                            component={NextLink}
                            href={`/cases/${caseId}/document/${doc.id}/${isUnderReview ? 'review' : 'view'}`}
                            variant="contained"
                            size="small"
                        >
                            {isUnderReview ? 'Review' : 'Open'}
                        </Button>
                    )}
                    {(doc.status === 'Error' || doc.status === 'Unprocessed') && (
                        <Tooltip title={isCaseFinalised ? "Cannot re-submit document." : "Re-submit document for processing"}>
                            <span>
                                <IconButton aria-label="resubmit" onClick={() => onResubmit(doc.id)} disabled={isCaseFinalised}>
                                    <RefreshIcon />
                                </IconButton>
                            </span>
                        </Tooltip>
                    )}
                    {POLLED_STATUSES.includes(doc.status) && (
                        <Tooltip title="Cancel processing">
                            <span>
                                <IconButton aria-label="cancel processing" onClick={() => onCancelProcessing(doc.id)}>
                                    <CloseIcon />
                                </IconButton>
                            </span>
                        </Tooltip>
                    )}
                    <Tooltip title={canDelete ? "Delete document" : "Cannot delete documents from a finalised case."}>
                        <span>
                            <IconButton aria-label="delete" onClick={() => onDelete(doc.id)} disabled={!canDelete}>
                                <DeleteIcon />
                            </IconButton>
                        </span>
                    </Tooltip>
                </Stack>
            }
        >
            <ListItemIcon>
                {doc.file_type === '.txt' ? <SubjectIcon /> : <ArticleIcon />}
            </ListItemIcon>
            <ListItemText
                primary={
                    <Stack direction="row" spacing={2} alignItems="center">
                        <Typography variant="body1">{doc.filename}</Typography>
                        <Chip
                            icon={getStatusChipIcon(doc.status)}
                            label={doc.status}
                            color={getStatusChipColor(doc.status)}
                            size="small"
                        />
                    </Stack>
                }
                secondary={
                    <>
                        {`Uploaded: ${new Date(doc.uploaded_at).toLocaleDateString('en-GB')}`}
                        {doc.status === 'Error' && PROCESSING_ERROR_MESSAGES[doc.processing_error] && (
                            <Typography component="span" variant="body2" color="error" display="block">
                                {PROCESSING_ERROR_MESSAGES[doc.processing_error]}
                            </Typography>
                        )}
                        {doc.status === 'Ready for Review' && (
                            // Clear of the buttons, which are laid over the row.
                            <Box component="span" sx={{ display: 'block', pr: 12 }}>
                                <ProcessingIssueLines issues={doc.processing_issues} />
                            </Box>
                        )}
                    </>
                }
            />
        </ListItem>
    )
}
