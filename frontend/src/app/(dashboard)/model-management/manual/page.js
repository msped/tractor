"use client"

import React, { useState, useEffect, useCallback } from 'react';
import { Container, Typography, Card, CardContent } from "@mui/material";
import { TrainingUpload } from "@/components/TrainingUpload";
import { TrainingDocList } from "@/components/TrainingDocList";
import { getTrainingDocs } from '@/services/trainingService';
import { toastError } from '@/api/toastError';

export default function TrainingPage() {
    const [docs, setDocs] = useState([]);

    const fetchDocs = useCallback(async () => {
        try {
            const data = await getTrainingDocs();
            setDocs(data);
        } catch (error) {
            toastError(error, 'Failed to load training documents. Please try again.');
        }
    }, []);

    useEffect(() => {
        fetchDocs();
    }, [fetchDocs]);

    const unprocessedDocsCount = docs.filter(d => !d.processed).length;

    return (
        <Container>
            <TrainingUpload onUpload={fetchDocs} unprocessedDocsCount={unprocessedDocsCount} totalDocsCount={docs.length} />
            <TrainingDocList docs={docs} refreshDocs={fetchDocs} />
            <Card sx={{ mt: 4 }}>
                <CardContent>
                    <Typography variant="h5" component="h3">
                        How to provide manual training data
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                        Upload labelled documents here to train the model. This helps improve
                        the model&apos;s accuracy in detecting and redacting data.
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
                        The only supported files for training are docx files. The document must
                        be highlighted using turquoise for Operational Data and bright green
                        for third-party information.
                    </Typography>
                    <Typography variant="h6" component="h4" sx={{ mt: 3 }}>
                        How a training run uses your documents
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                        Each run trains a new model from scratch on every document in the list
                        above, not just the new ones. So you only need to upload new documents:
                        the ones you uploaded before keep counting in every run.
                    </Typography>
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
                        Don&apos;t upload a document again. A second copy counts twice, so the model
                        gives its highlights more weight than the rest. To stop a document being
                        used, delete it from the list. Models you&apos;ve already trained keep what
                        they learned until you train and activate a new one.
                    </Typography>
                </CardContent>
            </Card>
        </Container>
    );
}
