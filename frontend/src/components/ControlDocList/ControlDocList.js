"use client"

import React, { useState } from 'react';
import {
    Button,
    Chip,
    Dialog,
    DialogActions,
    DialogContent,
    DialogContentText,
    DialogTitle,
    IconButton,
    Paper,
    Table,
    TableBody,
    TableCell,
    TableContainer,
    TableHead,
    TableRow,
    Tooltip,
    Typography,
} from '@mui/material';
import DeleteIcon from '@mui/icons-material/Delete';
import toast from 'react-hot-toast';
import { toastError } from '@/api/toastError';
import { DownloadTrainingDocButton } from '@/components/DownloadTrainingDocButton';
import { deleteControlDoc } from '@/services/controlSetService';

const hasNoHighlights = (doc) => doc.operational_highlights === 0 && doc.third_party_highlights === 0;

export const ControlDocList = ({ docs, refreshDocs }) => {
    // The target outlives `dialogOpen`, so its name doesn't vanish from the
    // dialog while it closes.
    const [dialogOpen, setDialogOpen] = useState(false);
    const [deleteTarget, setDeleteTarget] = useState(null);

    const openDialog = (doc) => {
        setDeleteTarget(doc);
        setDialogOpen(true);
    };

    const handleConfirmDelete = async () => {
        setDialogOpen(false);
        const toastId = toast.loading(`Deleting ${deleteTarget.name}...`);
        try {
            await deleteControlDoc(deleteTarget.id);
            toast.success('Document deleted successfully.', { id: toastId });
            if (refreshDocs) refreshDocs();
        } catch (error) {
            toastError(error, 'Failed to delete the document. Please try again.', { id: toastId });
        }
    };

    return (
        <>
            <Paper sx={{ p: 3 }}>
                <Typography variant="h6" gutterBottom>Control Documents</Typography>
                {docs.length === 0 ? (
                    <Typography color="text.secondary">No control documents yet.</Typography>
                ) : (
                    <TableContainer>
                        <Table>
                            <TableHead>
                                <TableRow>
                                    <TableCell>Filename</TableCell>
                                    <TableCell align="right">Operational Data highlights</TableCell>
                                    <TableCell align="right">Third-party highlights</TableCell>
                                    <TableCell>Uploaded By</TableCell>
                                    <TableCell>Uploaded At</TableCell>
                                    <TableCell>Actions</TableCell>
                                </TableRow>
                            </TableHead>
                            <TableBody>
                                {docs.map((doc) => (
                                    <TableRow key={doc.id}>
                                        <TableCell sx={{ wordBreak: 'break-word' }}>
                                            {doc.name}
                                            {hasNoHighlights(doc) && (
                                                <Tooltip title="Fine if nothing in it should be redacted. If something should be, check the colours are turquoise and bright green, then delete it and upload it again.">
                                                    <Chip label="No highlights" color="warning" size="small" variant="outlined" sx={{ ml: 1 }} />
                                                </Tooltip>
                                            )}
                                        </TableCell>
                                        <TableCell align="right">{doc.operational_highlights}</TableCell>
                                        <TableCell align="right">{doc.third_party_highlights}</TableCell>
                                        <TableCell>{doc.created_by_username ?? '—'}</TableCell>
                                        <TableCell>{new Date(doc.created_at).toLocaleString()}</TableCell>
                                        <TableCell sx={{ whiteSpace: 'nowrap' }}>
                                            <DownloadTrainingDocButton fileUrl={doc.original_file} filename={doc.name} />
                                            <Tooltip title="Delete Document">
                                                <IconButton onClick={() => openDialog(doc)} size="small">
                                                    <DeleteIcon />
                                                </IconButton>
                                            </Tooltip>
                                        </TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                    </TableContainer>
                )}
            </Paper>

            <Dialog open={dialogOpen} onClose={() => setDialogOpen(false)}>
                <DialogTitle>Confirm Deletion</DialogTitle>
                <DialogContent>
                    <DialogContentText>
                        Are you sure you want to delete &quot;{deleteTarget?.name}&quot; from the control set? This action cannot be undone.
                    </DialogContentText>
                </DialogContent>
                <DialogActions>
                    <Button onClick={() => setDialogOpen(false)}>Cancel</Button>
                    <Button onClick={handleConfirmDelete} color="error" variant="contained">Delete</Button>
                </DialogActions>
            </Dialog>
        </>
    );
};
