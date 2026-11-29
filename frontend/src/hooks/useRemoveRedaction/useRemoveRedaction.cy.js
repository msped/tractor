import { removalMessage } from './useRemoveRedaction';

const manual = { is_suggestion: false };
const suggestion = { is_suggestion: true };

describe('removalMessage', () => {
    it('keeps the single-item wording', () => {
        expect(removalMessage([manual])).to.equal('Redaction deleted.');
        expect(removalMessage([suggestion])).to.equal('Suggestion reverted to pending.');
    });

    it('counts several items of one kind', () => {
        expect(removalMessage([manual, manual])).to.equal('2 redactions deleted.');
        expect(removalMessage([suggestion, suggestion, suggestion])).to.equal('3 suggestions reverted to pending.');
    });

    it('names both kinds when a removal touched both', () => {
        expect(removalMessage([manual, suggestion, suggestion]))
            .to.equal('1 redaction deleted and 2 suggestions reverted to pending.');
    });
});
