"use client"

import React, { useState, useEffect, useCallback } from 'react';
import { Container, Typography, Card, CardContent } from '@mui/material';
import { ControlDocUpload } from '@/components/ControlDocUpload';
import { ControlDocList } from '@/components/ControlDocList';
import { getControlDocs } from '@/services/controlSetService';
import { toastError } from '@/api/toastError';

export default function ControlSetPage() {
    const [docs, setDocs] = useState([]);

    const fetchDocs = useCallback(async () => {
        try {
            setDocs(await getControlDocs());
        } catch (error) {
            toastError(error, 'Failed to load the control set. Please try again.');
        }
    }, []);

    useEffect(() => {
        fetchDocs();
    }, [fetchDocs]);

    return (
        <Container>
            <ControlDocUpload onUpload={fetchDocs} />
            <ControlDocList docs={docs} refreshDocs={fetchDocs} />
            <Card sx={{ mt: 4 }}>
                <CardContent>
                    <Typography variant="h5" component="h2">
                        What the control set is for
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                        A control set is a fixed group of documents with every correct redaction
                        highlighted. Every model can be checked against the same answers, so you
                        can tell whether a new model is better than the one you&apos;re using.
                    </Typography>
                    <Typography variant="h6" component="h3" sx={{ mt: 3 }}>
                        Preparing a control document
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                        Use a Word file (.docx). Highlight Operational Data in turquoise and
                        third-party information in bright green, the same as a training document.
                        Highlight everything that should be redacted and nothing else, because a
                        wrong highlight counts against every model. Check the number of highlights
                        in the list is what you expect.
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
                        Once it&apos;s uploaded, record the data subject&apos;s name, and their date
                        of birth if the document has it. Tractor needs them to tell the data
                        subject&apos;s own details from a third party&apos;s.
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
                        To change a control document&apos;s text or highlights, delete it and upload
                        the new version.
                    </Typography>
                    <Typography variant="h6" component="h3" sx={{ mt: 3 }}>
                        Keep these documents out of training
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                        A model does well on documents it has learned from, so its result would
                        look better than it is. Tractor refuses a document that&apos;s already been
                        used for training, and training leaves out any document that&apos;s in the
                        control set. It compares the text, so it can&apos;t recognise an edited copy
                        or a PDF of the same document. Keep those out of training yourself.
                    </Typography>
                </CardContent>
            </Card>
        </Container>
    );
}
