"use client";

import React, { useState } from 'react';
import useSWR from 'swr';
import {
    Typography,
    Button,
    Chip,
    CircularProgress,
    Alert,
    Box,
    Card,
    CardContent,
    Table,
    TableHead,
    TableBody,
    TableRow,
    TableCell,
    IconButton,
    Tooltip,
} from '@mui/material';
import DeleteIcon from '@mui/icons-material/Delete';
import ListAltIcon from '@mui/icons-material/ListAlt';
import { useSession } from "@/contexts/SessionContext";
import { getModels, setActiveModel, scoreModel, scoreAllModels, deleteModel } from '@/services/trainingService';
import { ActivateModelDialog } from '@/components/ActivateModelDialog';
import { ConfirmationDialog } from '@/components/ConfirmationDialog';
import {
    ControlScoreCells,
    ControlScoreHeadings,
    ControlScoreStatus,
    ScoreButton,
    isScoreNeeded,
    isScoring,
} from '@/components/ControlScore';
import { ModelScoreDialog } from '@/components/ModelScoreDialog';
import { formatScore } from '@/utils/formatScore';
import toast from 'react-hot-toast';
import { toastError } from '@/api/toastError';

const INITIAL_DISPLAY_COUNT = 5;

const SCORING_REFRESH_MS = 3000;
// Room for a chip under a long name, so a row stays put as its score changes.
const SCORED_ROW_HEIGHT = 72;

export const ModelManagementCard = () => {
    const { session } = useSession();
    const { data: models, error, isLoading, mutate } = useSWR(
        session?.user?.id ? ['models'] : null,
        () => getModels(),
        {
            // Scoring happens on the server, so watch for it to finish.
            refreshInterval: (latest) =>
                latest?.some((model) => isScoring(model.control_score)) ? SCORING_REFRESH_MS : 0,
        }
    );
    const [isSubmitting, setIsSubmitting] = useState(null);
    const [requestingScore, setRequestingScore] = useState(null);
    const [isRequestingAll, setIsRequestingAll] = useState(false);
    const [confirmDeleteModel, setConfirmDeleteModel] = useState(null);
    const [confirmActivation, setConfirmActivation] = useState(null);
    const [shownScore, setShownScore] = useState(null);
    const [showAll, setShowAll] = useState(false);

    const handleSetActive = async (modelId, options) => {
        setIsSubmitting(modelId);
        try {
            const comparison = await setActiveModel(modelId, options);
            if (comparison) {
                setConfirmActivation({ modelId, comparison });
                return;
            }
            setConfirmActivation(null);
            toast.success('Model activated successfully!');
            await mutate();
        } catch (e) {
            setConfirmActivation(null);
            toastError(e, 'Failed to activate model.');
        } finally {
            setIsSubmitting(null);
        }
    };

    const handleScore = async (modelId) => {
        setRequestingScore(modelId);
        try {
            await scoreModel(modelId);
        } catch (e) {
            toastError(e, 'Failed to score model.');
        } finally {
            await mutate();
            setRequestingScore(null);
        }
    };

    const handleScoreAll = async () => {
        setIsRequestingAll(true);
        try {
            await scoreAllModels();
        } catch (e) {
            toastError(e, 'Failed to score models.');
        } finally {
            await mutate();
            setIsRequestingAll(false);
        }
    };

    const handleDeleteConfirm = async () => {
        const modelId = confirmDeleteModel.id;
        setConfirmDeleteModel(null);
        setIsSubmitting(modelId);
        try {
            await deleteModel(modelId);
            toast.success('Model deleted successfully.');
            await mutate();
        } catch (e) {
            toastError(e, 'Failed to delete model.');
        } finally {
            setIsSubmitting(null);
        }
    };

    // The server sends a control score for every model once there's a control set.
    const hasControlSet = !!models?.some((model) => model.control_score);
    // Counts models hidden behind Show more too, since they're scored as well.
    const toScoreCount = models?.filter((model) => isScoreNeeded(model.control_score)).length ?? 0;

    const displayedModels = models && !showAll ? models.slice(0, INITIAL_DISPLAY_COUNT) : models;

    return (
        <>
        <ConfirmationDialog
            open={!!confirmDeleteModel}
            onClose={() => setConfirmDeleteModel(null)}
            onConfirm={handleDeleteConfirm}
            title="Delete Model"
            description={`Are you sure you want to delete "${confirmDeleteModel?.name}"? This will also remove the model files from disk and cannot be undone.`}
            confirmLabel="Delete"
            confirmColor="error"
        />
        <ModelScoreDialog model={shownScore} onClose={() => setShownScore(null)} />
        <ActivateModelDialog
            comparison={confirmActivation?.comparison}
            onClose={() => setConfirmActivation(null)}
            onConfirm={() => handleSetActive(confirmActivation.modelId, { confirm: true })}
            loading={isSubmitting !== null}
        />
        <Card>
            <CardContent>
                <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
                    <Typography variant="h6" component="h2" gutterBottom>
                        Active Redaction Model
                    </Typography>
                    {/* With only one to score, its own button does the same. */}
                    {toScoreCount > 1 && (
                        <Button
                            variant="outlined"
                            size="small"
                            onClick={handleScoreAll}
                            loading={isRequestingAll}
                            loadingPosition="start"
                            sx={{ minWidth: 130, whiteSpace: 'nowrap' }}
                        >
                            Score all ({toScoreCount})
                        </Button>
                    )}
                </Box>
                <Typography color="text.secondary" variant='body2' sx={{ mb: 3 }}>
                    Select the trained SpanCat model to use for OPERATIONAL entity detection. GLiNER handles THIRD_PARTY entities automatically.
                </Typography>
                {hasControlSet && (
                    <Typography color="text.secondary" variant="body2" sx={{ mb: 3 }}>
                        The figures show how each model does on its own on the control set, for Operational
                        Data. Missed is how much of the highlighted text it didn&apos;t mark. Highlights
                        missed counts those where it marked nothing at all. Marked unnecessarily is how much of the
                        text it marked isn&apos;t highlighted. Lower is better for all three.
                    </Typography>
                )}
                {isLoading && <Box sx={{ display: 'flex', justifyContent: 'center', my: 3 }}><CircularProgress /></Box>}
                {error && <Alert severity="error">{error.message}</Alert>}
                {models && (
                    models.length > 0 ? (
                        <>
                            <Table size="small">
                                <TableHead>
                                    <TableRow>
                                        <TableCell>Name</TableCell>
                                        <TableCell>Created</TableCell>
                                        {hasControlSet
                                            ? <ControlScoreHeadings of="trained" />
                                            : ['Precision', 'Recall', 'F1 Score'].map((heading) => (
                                                <TableCell key={heading}>{heading}</TableCell>
                                            ))}
                                        <TableCell></TableCell>
                                    </TableRow>
                                </TableHead>
                                <TableBody>
                                    {displayedModels.map((model) => (
                                        <TableRow key={model.id} sx={hasControlSet ? { height: SCORED_ROW_HEIGHT } : undefined}>
                                            <TableCell>
                                                <Box sx={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', columnGap: 1, rowGap: 0.25 }}>
                                                    <Typography variant="subtitle2" component="span">{model.name}</Typography>
                                                    {model.is_active && <Chip label="Active" color="success" size="small" />}
                                                    {model.control_score && <ControlScoreStatus score={model.control_score} />}
                                                </Box>
                                            </TableCell>
                                            <TableCell>{new Date(model.created_at).toLocaleString('en-GB')}</TableCell>
                                            {hasControlSet ? (
                                                <ControlScoreCells figures={model.control_score?.figures} />
                                            ) : (
                                                <>
                                                    <TableCell>{formatScore(model.precision)}</TableCell>
                                                    <TableCell>{formatScore(model.recall)}</TableCell>
                                                    <TableCell>{formatScore(model.f1_score)}</TableCell>
                                                </>
                                            )}
                                            <TableCell>
                                                <Box sx={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: 1 }}>
                                                    {model.control_score?.figures && (
                                                        <Tooltip title="All figures">
                                                            <IconButton
                                                                aria-label="all figures"
                                                                onClick={() => setShownScore(model)}
                                                                size="small"
                                                            >
                                                                <ListAltIcon />
                                                            </IconButton>
                                                        </Tooltip>
                                                    )}
                                                    {hasControlSet && (
                                                        <ScoreButton
                                                            score={model.control_score}
                                                            isRequesting={requestingScore === model.id}
                                                            onClick={() => handleScore(model.id)}
                                                        />
                                                    )}
                                                    <Button
                                                        variant="contained"
                                                        onClick={() => handleSetActive(model.id)}
                                                        disabled={model.is_active || isSubmitting !== null}
                                                        size="small"
                                                        sx={{ whiteSpace: 'nowrap' }}
                                                    >
                                                        {isSubmitting === model.id ? <CircularProgress color="inherit" size={20} /> : 'Set Active'}
                                                    </Button>
                                                    <IconButton
                                                        aria-label="delete model"
                                                        color="error"
                                                        onClick={() => setConfirmDeleteModel(model)}
                                                        disabled={isSubmitting !== null}
                                                        size="small"
                                                    >
                                                        <DeleteIcon />
                                                    </IconButton>
                                                </Box>
                                            </TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                            {models.length > INITIAL_DISPLAY_COUNT && (
                                <Box sx={{ display: 'flex', justifyContent: 'center', mt: 1 }}>
                                    <Button variant="text" onClick={() => setShowAll((prev) => !prev)}>
                                        {showAll ? 'Show less' : 'Show more'}
                                    </Button>
                                </Box>
                            )}
                        </>
                    ) : (
                        <Typography color="text.secondary" sx={{ textAlign: 'center', py: 3 }}>No trained models found.</Typography>
                    )
                )}
            </CardContent>
        </Card>
        </>
    );
}
