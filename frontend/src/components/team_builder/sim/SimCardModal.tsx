import { CardDetail } from '../../cards/CardDetail';
import { Modal } from '../../shared/Modal';
import { SIM_STATS_TOOLTIP } from './simStatColumns';
import type { useCardLinks } from './useCardLinks';

/** The card opened from a sim's player list (`useCardLinks`), with what he did in the simulated season. */
export function SimCardModal({ links: { selected, selectedSimStats, close }, size }: { links: ReturnType<typeof useCardLinks>; size?: 'xl' }) {
    return (
        <div className={selected ? '' : 'hidden pointer-events-none'}>
            <Modal onClose={close} isVisible={!!selected} size={size}>
                <CardDetail showdownBotCardData={selected} hideTrendGraphs={true} context="sim_result" parent="sim_result" simStats={selectedSimStats} tooltip={selectedSimStats ? SIM_STATS_TOOLTIP : undefined} />
            </Modal>
        </div>
    );
}
