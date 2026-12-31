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
import EditIcon from '@mui/icons-material/Edit';
import toast from 'react-hot-toast';
import { toastError } from '@/api/toastError';
import { ControlDocDataSubjectDialog } from '@/components/ControlDocDataSubjectDialog';
import { DownloadTrainingDocButton } from '@/components/DownloadTrainingDocButton';
import { deleteControlDoc } from '@/services/controlSetService';

const hasNoHighlights = (doc) => doc.operational_highlights === 0 && doc.third_party_highlights === 0;

// In UTC, because that's how a date without a time is read. In local time,
// UK dates before 1847 come out a day early, and 01/01/1800 stands for "not
// known".
const formatDob = (dob) => new Date(dob).toLocaleDateString('en-GB', { timeZone: 'UTC' });

const DataSubject = ({ doc }) => (
    <>
        {doc.data_subject_name || (
            <Tooltip title="Record whose document this is, so their own details can be told from a third party's.">
                <Chip label="No data subject" color="warning" size="small" variant="outlined" />
            </Tooltip>
        )}
        {doc.data_subject_dob && (
            <Typography variant="body2" color="text.secondary">
                Born {formatDob(doc.data_subject_dob)}
            </Typography>
        )}
    </>
);

export const ControlDocList = ({ docs, refreshDocs }) => {
    // The target outlives `dialogOpen`, so its name doesn't vanish from the
    // dialog while it closes.
    const [dialogOpen, setDialogOpen] = useState(false);
    const [deleteTarget, setDeleteTarget] = useState(null);
    const [editTarget, setEditTarget] = useState(null);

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
                                    <TableCell>Data subject</TableCell>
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
                                        <TableCell sx={{ wordBreak: 'break-word' }}>
                                            <DataSubject doc={doc} />
                                        </TableCell>
                                        <TableCell align="right">{doc.operational_highlights}</TableCell>
                                        <TableCell align="right">{doc.third_party_highlights}</TableCell>
                                        <TableCell>{doc.created_by_username ?? '—'}</TableCell>
                                        <TableCell>{new Date(doc.created_at).toLocaleString()}</TableCell>
                                        <TableCell sx={{ whiteSpace: 'nowrap' }}>
                                            <Tooltip title="Edit Data Subject">
                                                <IconButton onClick={() => setEditTarget(doc)} size="small">
                                                    <EditIcon />
                                                </IconButton>
                                            </Tooltip>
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

            {editTarget && (
                <ControlDocDataSubjectDialog
                    doc={editTarget}
                    onClose={() => setEditTarget(null)}
                    onSaved={refreshDocs}
                />
            )}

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
