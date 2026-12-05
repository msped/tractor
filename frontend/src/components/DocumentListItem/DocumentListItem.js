import React, { useEffect } from 'react';
import {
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
import NextLink from 'next/link';
import { useSession } from "@/contexts/SessionContext";

import { getDocument } from '@/services/documentService';

const getStatusChipColor = (status) => {
    switch (status) {
        case 'Unprocessed':
            return 'default';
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

// Why a document is in Error, from the API's `processing_error`.
const PROCESSING_ERROR_MESSAGES = {
    timed_out: 'Processing took longer than the time limit. Re-submit to try again.',
    no_text: 'No text could be read from this file.',
    interrupted: 'Processing stopped before it finished. Re-submit to try again.',
    failed: 'Processing failed. Re-submit to try again.',
};

export const DocumentListItem = ({
    doc,
    caseId,
    onDelete,
    onResubmit,
    onCancelProcessing,
    handleDocumentUpdate,
    isCaseFinalised,
    isUnderReview = false
}) => {

    const { session } = useSession();

    // This useEffect handles polling for a newly uploaded document.
    // Once the status is no longer 'Processing', it calls the parent's update function
    // and stops its own polling.
    useEffect(() => {
        if (doc.status !== 'Processing' || !session?.user) {
            return;
        }

        const intervalId = setInterval(async () => {
            try {
                const updatedDoc = await getDocument(doc.id);
                if (updatedDoc.status !== 'Processing') {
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
                    {doc.status === 'Processing' && (
                        <Tooltip title="Cancel processing">
                            <span>
                                <IconButton aria-label="cancel processing" onClick={() => onCancelProcessing(doc.id)}>
                                    <CloseIcon />
                                </IconButton>
                            </span>
                        </Tooltip>
                    )}
                    <Tooltip title={isCaseFinalised ? "Cannot delete documents from a finalised case." : "Delete document"}>
                        <span>
                            <IconButton aria-label="delete" onClick={() => onDelete(doc.id)} disabled={isCaseFinalised}>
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
                            icon={doc.status === 'Processing' && (
                                <CircularProgress size={10} />
                            )}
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
                    </>
                }
            />
        </ListItem>
    )
}
