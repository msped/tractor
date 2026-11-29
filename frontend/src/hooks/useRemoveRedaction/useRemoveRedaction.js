import { useCallback } from 'react';
import { createRedaction, updateRedaction, deleteRedaction } from '@/services/redactionService';
import { decisionWriteFor } from '@/utils/redactionDecision';
import toast from 'react-hot-toast';
import { toastError } from '@/api/toastError';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

// One message for a whole removal, however many parts it touched: a manual
// redaction is deleted, a suggestion goes back to pending.
export function removalMessage(snapshots) {
    const deleted = snapshots.filter(s => !s.is_suggestion).length;
    const reverted = snapshots.length - deleted;
    if (snapshots.length === 1) {
        return deleted ? "Redaction deleted." : "Suggestion reverted to pending.";
    }
    const parts = [];
    if (deleted) parts.push(`${plural(deleted, 'redaction')} deleted`);
    if (reverted) parts.push(`${plural(reverted, 'suggestion')} reverted to pending`);
    return `${parts.join(' and ')}.`;
}

export function useRemoveRedaction({
    documentId,
    extractedText,
    redactions,
    setRedactions,
    pushHistory,
    displaySections,
}) {
    const applySingle = useCallback((updated) => {
        setRedactions(prev => prev.map(r => r.id === updated.id ? updated : r));
    }, [setRedactions]);

    // Internal helper: perform the remove API call + state update without pushing
    // history or telling the user. Callers show one toast for the whole action.
    const _removeRedactionById = useCallback(async (redactionToRemove) => {
        if (!redactionToRemove.is_suggestion) {
            await deleteRedaction(redactionToRemove.id);
            setRedactions(prev => prev.filter(r => r.id !== redactionToRemove.id));
        } else {
            applySingle(await updateRedaction(
                redactionToRemove.id,
                { is_accepted: false }
            ));
        }
    }, [applySingle, setRedactions]);

    const handleRemoveRedaction = useCallback(async (redactionId) => {
        const snap = redactions.find(r => r.id === redactionId);
        if (!snap) return;
        try {
            await _removeRedactionById(snap);
            toast.success(removalMessage([snap]));
            if (!snap.is_suggestion) {
                // Manual redaction deleted — undo recreates it
                let currentId = snap.id;
                pushHistory(
                    async () => {
                        const created = await createRedaction(documentId, {
                            text: snap.text,
                            start_char: snap.start_char,
                            end_char: snap.end_char,
                            document: documentId,
                            redaction_type: snap.redaction_type,
                            is_suggestion: false,
                            is_accepted: true,
                            exemption: snap.exemption ?? null,
                        });
                        currentId = created.id;
                        setRedactions(prev => [...prev, created]);
                    },
                    async () => {
                        await deleteRedaction(currentId);
                        setRedactions(prev => prev.filter(r => r.id !== currentId));
                    }
                );
            } else {
                // AI suggestion reverted to pending — undo restores prior state
                pushHistory(
                    async () => applySingle(await updateRedaction(snap.id, decisionWriteFor(snap))),
                    async () => applySingle(await updateRedaction(snap.id, { is_accepted: false }))
                );
            }
        } catch (error) {
            toastError(error, "Failed to remove redaction. Please try again.");
        }
    }, [redactions, pushHistory, _removeRedactionById, documentId, applySingle, setRedactions]);

    // When Remove tool is active and text is selected, trim/remove the overlapping accepted redaction(s).
    const handleRemoveSelect = useCallback(async (selection) => {
        const selStart = selection.start_char;
        const selEnd = selection.end_char;

        const overlapping = redactions.filter(r =>
            (r.is_accepted || !r.is_suggestion) &&
            r.start_char < selEnd && r.end_char > selStart
        );

        if (overlapping.length === 0) return;

        const snapshots = overlapping.map(r => ({ ...r }));

        // For split operations a new record is created; track its ID so undo can delete it.
        // Using a mutable ref-style variable so redo can keep it current after re-creation.
        let splitCreatedId = null;

        try {
            for (const r of overlapping) {
                const fullyContained = selStart <= r.start_char && selEnd >= r.end_char;
                const trimEnd = !fullyContained && selEnd >= r.end_char;
                const trimStart = !fullyContained && selStart <= r.start_char;
                const splitMiddle = !fullyContained && !trimEnd && !trimStart;

                if (fullyContained) {
                    if (!r.is_suggestion) {
                        await deleteRedaction(r.id);
                        setRedactions(prev => prev.filter(x => x.id !== r.id));
                    } else {
                        applySingle(await updateRedaction(r.id, { is_accepted: false }));
                    }
                } else if (trimEnd) {
                    applySingle(await updateRedaction(r.id, {
                        end_char: selStart,
                        text: extractedText.substring(r.start_char, selStart),
                    }));
                } else if (trimStart) {
                    applySingle(await updateRedaction(r.id, {
                        start_char: selEnd,
                        text: extractedText.substring(selEnd, r.end_char),
                    }));
                } else if (splitMiddle) {
                    applySingle(await updateRedaction(r.id, {
                        end_char: selStart,
                        text: extractedText.substring(r.start_char, selStart),
                    }));
                    const createdSecond = await createRedaction(documentId, {
                        text: extractedText.substring(selEnd, r.end_char),
                        start_char: selEnd,
                        end_char: r.end_char,
                        document: documentId,
                        redaction_type: r.redaction_type,
                        is_suggestion: r.is_suggestion,
                        is_accepted: r.is_accepted,
                        exemption: r.exemption ?? null,
                    });
                    setRedactions(prev => [...prev, createdSecond]);
                    splitCreatedId = createdSecond.id;
                }
            }
        } catch (error) {
            toastError(error, "Failed to modify redaction. Please try again.");
            return;
        }

        pushHistory(
            async () => {
                // Undo: restore all original positions/state
                for (const snap of snapshots) {
                    const fullyContained = selStart <= snap.start_char && selEnd >= snap.end_char;
                    const splitMiddle = !fullyContained && selStart > snap.start_char && selEnd < snap.end_char;

                    if (fullyContained) {
                        if (!snap.is_suggestion) {
                            const created = await createRedaction(documentId, {
                                text: snap.text, start_char: snap.start_char, end_char: snap.end_char,
                                document: documentId, redaction_type: snap.redaction_type,
                                is_suggestion: false, is_accepted: true, exemption: snap.exemption ?? null,
                            });
                            setRedactions(prev => [...prev, created]);
                        } else {
                            applySingle(await updateRedaction(snap.id, decisionWriteFor(snap)));
                        }
                    } else {
                        applySingle(await updateRedaction(snap.id, {
                            start_char: snap.start_char, end_char: snap.end_char, text: snap.text,
                        }));
                        if (splitMiddle && splitCreatedId) {
                            await deleteRedaction(splitCreatedId);
                            setRedactions(prev => prev.filter(r => r.id !== splitCreatedId));
                            splitCreatedId = null;
                        }
                    }
                }
            },
            async () => {
                // Redo: re-apply the trim/remove operations
                for (const snap of snapshots) {
                    const fullyContained = selStart <= snap.start_char && selEnd >= snap.end_char;
                    const trimEnd = !fullyContained && selEnd >= snap.end_char;
                    const trimStart = !fullyContained && selStart <= snap.start_char;
                    const splitMiddle = !fullyContained && !trimEnd && !trimStart;

                    if (fullyContained) {
                        if (!snap.is_suggestion) {
                            await deleteRedaction(snap.id);
                            setRedactions(prev => prev.filter(r => r.id !== snap.id));
                        } else {
                            applySingle(await updateRedaction(snap.id, { is_accepted: false }));
                        }
                    } else if (trimEnd) {
                        applySingle(await updateRedaction(snap.id, {
                            end_char: selStart, text: extractedText.substring(snap.start_char, selStart),
                        }));
                    } else if (trimStart) {
                        applySingle(await updateRedaction(snap.id, {
                            start_char: selEnd, text: extractedText.substring(selEnd, snap.end_char),
                        }));
                    } else if (splitMiddle) {
                        applySingle(await updateRedaction(snap.id, {
                            end_char: selStart, text: extractedText.substring(snap.start_char, selStart),
                        }));
                        const created = await createRedaction(documentId, {
                            text: extractedText.substring(selEnd, snap.end_char),
                            start_char: selEnd, end_char: snap.end_char,
                            document: documentId, redaction_type: snap.redaction_type,
                            is_suggestion: snap.is_suggestion, is_accepted: snap.is_accepted,
                            exemption: snap.exemption ?? null,
                        });
                        setRedactions(prev => [...prev, created]);
                        splitCreatedId = created.id;
                    }
                }
            }
        );
    }, [redactions, pushHistory, documentId, extractedText, applySingle, setRedactions]);

    // When the REMOVE tool is active and a highlight is clicked in the document,
    // find all IDs in the same merge group and remove them as a single undo step.
    const handleUnhighlightClick = useCallback(async (clickedId) => {
        let targetIds = [clickedId];
        outer: for (const section of Object.values(displaySections)) {
            for (const item of section.items) {
                const candidates = item.isGroup
                    ? item.items.flatMap(gi => gi.ids ?? [gi.id])
                    : (item.ids ?? [item.id]);
                if (candidates.includes(clickedId)) {
                    targetIds = candidates;
                    break outer;
                }
            }
        }

        const snapshots = targetIds.map(id => redactions.find(r => r.id === id)).filter(Boolean);
        if (snapshots.length === 0) return;

        try {
            await Promise.all(snapshots.map(snap => _removeRedactionById(snap)));
        } catch (error) {
            toastError(error, "Failed to remove redaction. Please try again.");
            return;
        }
        toast.success(removalMessage(snapshots));

        pushHistory(
            async () => {
                for (const snap of snapshots) {
                    if (!snap.is_suggestion) {
                        const created = await createRedaction(documentId, {
                            text: snap.text,
                            start_char: snap.start_char,
                            end_char: snap.end_char,
                            document: documentId,
                            redaction_type: snap.redaction_type,
                            is_suggestion: false,
                            is_accepted: true,
                            exemption: snap.exemption ?? null,
                        });
                        setRedactions(prev => [...prev, created]);
                    } else {
                        const restored = await updateRedaction(snap.id, decisionWriteFor(snap));
                        setRedactions(prev => prev.map(r => r.id === snap.id ? restored : r));
                    }
                }
            },
            async () => {
                await Promise.all(snapshots.map(snap => _removeRedactionById(snap)));
            }
        );
    }, [displaySections, redactions, pushHistory, _removeRedactionById, documentId, setRedactions]);

    return {
        handleRemoveRedaction,
        handleRemoveSelect,
        handleUnhighlightClick,
    };
}
