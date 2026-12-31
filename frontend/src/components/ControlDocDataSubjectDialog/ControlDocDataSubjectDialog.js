"use client"

import React, { useState } from 'react';
import {
    Button,
    Dialog,
    DialogActions,
    DialogContent,
    DialogContentText,
    DialogTitle,
    TextField,
} from '@mui/material';
import toast from 'react-hot-toast';
import { toastError } from '@/api/toastError';
import { updateControlDocDataSubject } from '@/services/controlSetService';

/** Mount it for one document at a time: the fields start from *doc*. */
export const ControlDocDataSubjectDialog = ({ doc, onClose, onSaved }) => {
    const [name, setName] = useState(doc.data_subject_name);
    const [dob, setDob] = useState(doc.data_subject_dob ?? '');
    const [saving, setSaving] = useState(false);

    const handleSubmit = async (event) => {
        event.preventDefault();
        setSaving(true);
        try {
            await updateControlDocDataSubject(doc.id, {
                data_subject_name: name,
                data_subject_dob: dob || null,
            });
            toast.success('Data subject saved.');
            onClose();
            if (onSaved) onSaved();
        } catch (error) {
            toastError(error, 'Failed to save the data subject. Please try again.');
            setSaving(false);
        }
    };

    return (
        <Dialog
            open
            onClose={saving ? undefined : onClose}
            fullWidth
            maxWidth="sm"
            slotProps={{ paper: { component: 'form', onSubmit: handleSubmit, noValidate: true, autoComplete: 'off' } }}
        >
            <DialogTitle>Data Subject</DialogTitle>
            <DialogContent>
                <DialogContentText sx={{ wordBreak: 'break-word' }}>
                    The person &quot;{doc.name}&quot; would be disclosed to, as they&apos;d be recorded on a case.
                </DialogContentText>
                <TextField
                    margin="normal"
                    fullWidth
                    autoFocus
                    id="data_subject_name"
                    label="Data Subject Name"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    disabled={saving}
                    slotProps={{ htmlInput: { maxLength: 255 } }}
                />
                <TextField
                    margin="normal"
                    fullWidth
                    id="data_subject_dob"
                    label="Data Subject Date of Birth"
                    type="date"
                    value={dob}
                    onChange={(e) => setDob(e.target.value)}
                    disabled={saving}
                    slotProps={{ inputLabel: { shrink: true } }}
                    helperText="Optional"
                />
            </DialogContent>
            <DialogActions>
                <Button onClick={onClose} disabled={saving}>Cancel</Button>
                <Button type="submit" variant="contained" loading={saving}>Save</Button>
            </DialogActions>
        </Dialog>
    );
};
