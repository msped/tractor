/** A share as a percentage, or N/A when there's nothing to take a share of. */
export const formatScore = (score) => {
    if (score === null || score === undefined) return 'N/A';
    return `${(score * 100).toFixed(2)}%`;
};
