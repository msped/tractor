import React from 'react';
import { redirect } from 'next/navigation';
import { DocumentViewComponent } from '@/components/DocumentViewComponent';
import { Box, Alert } from '@mui/material';
import { getDocumentForReview } from '@/services/documentService';

export const metadata = { title: 'View Document' };

export default async function page({ params }) {
    const { caseId, documentId } = await params;

    let documentData = null;
    let redactions = [];
    let fetchError = null;

    try {
        // The review endpoint, not the plain document one, so the view is audited.
        documentData = await getDocumentForReview(caseId, documentId);
        const allRedactions = documentData.redactions || [];

        // For the view page, we only care about redactions that have been confirmed.
        // These are either AI suggestions that were accepted, or manual redactions.
        redactions = allRedactions.filter(r => r.is_accepted || !r.is_suggestion);

    } catch (error) {
        if (error.status === 401) {
            redirect(`/api/auth/refresh-session?next=/cases/${caseId}/document/${documentId}/view`);
        }
        console.error("Failed to fetch document for view:", error);
        fetchError = "There was an issue retrieving the document. Please try again later.";
    }

    if (fetchError) {
        return (
            <Box sx={{ p: 4, display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100%' }}>
                <Alert severity="error">{fetchError}</Alert>
            </Box>
        );
    }

    return <DocumentViewComponent caseId={caseId} document={documentData} redactions={redactions} />;
}
