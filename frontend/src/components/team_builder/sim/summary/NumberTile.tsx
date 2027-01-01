import { SectionCard, type SectionAction } from '../SectionCard';

/** One number and a few words on it. */
export function NumberTile({ title, value, note, info, action }: { title: string; value: string; note: string; info?: string; action?: SectionAction }) {
    return (
        <SectionCard title={title} info={info} action={action}>
            <p className="font-display-upright text-[32px] leading-none tabular-nums text-(--text-primary)">{value}</p>
            <p className="text-[12px] text-(--text-tertiary)">{note}</p>
        </SectionCard>
    );
}
