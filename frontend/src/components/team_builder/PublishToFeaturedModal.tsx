import { useEffect, useMemo, useState } from 'react';
import { Modal } from '../shared/Modal';
import CustomSelect, { type SelectOption } from '../shared/CustomSelect';
import {
    fetchAdminCollections, upsertAdminCollection, publishTeam,
    type Team, type TeamCollection,
} from '../../api/userTeams';
import { FaSpinner } from 'react-icons/fa6';

import { fieldClass, FIELD_LABEL_CLASS } from '../shared/fieldStyles';
import { buttonClass } from '../shared/buttonStyles';
type PublishToFeaturedModalProps = {
    token: string;
    /** The team being published (the admin's working copy — left untouched, deep-copied server-side). */
    team: Team;
    onClose: () => void;
    onPublished: (published: Team) => void;
};

const NEW = '__new__';

const inputClass = fieldClass('md', 'w-full placeholder:text-(--text-tertiary) focus:outline-none');

export function PublishToFeaturedModal({ token, team, onClose, onPublished }: PublishToFeaturedModalProps) {
    const [collections, setCollections] = useState<TeamCollection[] | null>(null);
    const [collectionSlug, setCollectionSlug] = useState<string>('');
    const [newSlug, setNewSlug] = useState('');
    const [newTitle, setNewTitle] = useState('');
    const [newEmoji, setNewEmoji] = useState('');
    const [collectionDescription, setCollectionDescription] = useState('');
    const [subtitle, setSubtitle] = useState(team.subtitle ?? '');
    const [credit, setCredit] = useState(team.credit ?? '');
    const [sortIndex, setSortIndex] = useState<string>('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        fetchAdminCollections(token)
            .then(all => {
                // Tagged collections are Community sections: they fill themselves, so nothing is published into them.
                const list = all.filter(c => !c.tag);
                setCollections(list);
                setCollectionSlug(list[0]?.slug ?? NEW);
            })
            .catch(err => setError(err.message ?? 'Failed to load collections.'));
    }, [token]);

    const options: SelectOption[] = useMemo(() => [
        ...(collections ?? []).map(c => ({ value: c.slug, label: `${c.cover_emoji ? c.cover_emoji + ' ' : ''}${c.title}` })),
        { value: NEW, label: '+ New collection…' },
    ], [collections]);

    const creatingNew = collectionSlug === NEW;
    const selectedCollection = useMemo(
        () => (creatingNew ? null : collections?.find(c => c.slug === collectionSlug) ?? null),
        [collections, collectionSlug, creatingNew],
    );

    // Keep the description field in sync with whichever collection is selected, so editing
    // it here updates that collection rather than leaving behind a stale value from before.
    useEffect(() => {
        setCollectionDescription(creatingNew ? '' : selectedCollection?.description ?? '');
    }, [creatingNew, selectedCollection]);

    async function handlePublish() {
        setBusy(true);
        setError(null);
        try {
            let slug = collectionSlug;
            if (creatingNew) {
                const cleanSlug = newSlug.trim().toLowerCase().replace(/[^a-z0-9_-]/g, '-');
                if (!cleanSlug || !newTitle.trim()) throw new Error('New collection needs a slug and title.');
                const created = await upsertAdminCollection(token, {
                    slug: cleanSlug, title: newTitle.trim(), cover_emoji: newEmoji.trim() || undefined,
                    description: collectionDescription.trim() || undefined, create_only: true,
                });
                slug = created.slug;
                // It exists now, so if publishing fails, a retry should publish into it, not create it again
                setCollections(previous => [...(previous ?? []), created]);
                setCollectionSlug(slug);
            } else if (selectedCollection && collectionDescription.trim() !== (selectedCollection.description ?? '')) {
                await upsertAdminCollection(token, {
                    slug: selectedCollection.slug, title: selectedCollection.title,
                    description: collectionDescription.trim() || null,
                });
            }
            const published = await publishTeam(token, {
                source_team_id: team.team_id,
                collection_slug: slug,
                subtitle: subtitle.trim() || null,
                credit: credit.trim() || null,
                collection_sort_index: sortIndex.trim() ? Number(sortIndex) : null,
                strategy_deck: team.strategy_deck ?? null,
            });
            onPublished(published);
        } catch (err) {
            setError(err instanceof Error ? err.message : 'Failed to publish.');
            setBusy(false);
        }
    }

    return (
        <Modal
            title="Publish to Featured"
            subtitle="Deep-copies this roster into a public, curated collection. Your working copy stays editable."
            size="md"
            onClose={onClose}
            footer={
                <div className="flex justify-end gap-2">
                    <button type="button" onClick={onClose}
                        className={buttonClass('ghost', 'sm')}>
                        Cancel
                    </button>
                    <button type="button" onClick={handlePublish} disabled={busy || collections === null}
                        className={buttonClass('primary', 'sm')}>
                        {busy && <FaSpinner className="animate-spin" />} Publish
                    </button>
                </div>
            }
        >
            {collections === null ? (
                <div className="flex flex-col gap-3 p-4 animate-pulse" aria-label="Loading collections">
                    {Array.from({ length: 4 }, (_, i) => (
                        <div key={i} className="space-y-1">
                            <div className="h-3 w-24 rounded-plate bg-(--background-tertiary)" />
                            <div className="h-10 rounded-control bg-(--background-tertiary)" />
                        </div>
                    ))}
                </div>
            ) : (
                <div className="flex flex-col gap-3 p-4">
                    <label className="flex flex-col gap-1">
                        <span className={FIELD_LABEL_CLASS}>Collection</span>
                        <CustomSelect
                            value={collectionSlug}
                            onChange={setCollectionSlug}
                            options={options}
                                                    />
                    </label>

                    {creatingNew && (
                        <div className="grid grid-cols-3 gap-2">
                            <label className="flex flex-col gap-1 col-span-2">
                                <span className={FIELD_LABEL_CLASS}>New collection title</span>
                                <input className={inputClass} value={newTitle} onChange={e => setNewTitle(e.target.value)} placeholder="All-Time Lineups" />
                            </label>
                            <label className="flex flex-col gap-1">
                                <span className={FIELD_LABEL_CLASS}>Emoji</span>
                                <input className={inputClass} value={newEmoji} onChange={e => setNewEmoji(e.target.value)} placeholder="🏆" />
                            </label>
                            <label className="flex flex-col gap-1 col-span-3">
                                <span className={FIELD_LABEL_CLASS}>Slug</span>
                                <input className={inputClass} value={newSlug} onChange={e => setNewSlug(e.target.value)} placeholder="all-time-lineups" />
                            </label>
                            <label className="flex flex-col gap-1 col-span-3">
                                <span className={FIELD_LABEL_CLASS}>Description <span className="normal-case tracking-normal font-normal">(shown under the title)</span></span>
                                <input className={inputClass} value={collectionDescription} onChange={e => setCollectionDescription(e.target.value)} placeholder="Teams featured by the creator of Showdown Bot." />
                            </label>
                        </div>
                    )}

                    {!creatingNew && (
                        <label className="flex flex-col gap-1">
                            <span className={FIELD_LABEL_CLASS}>Collection description <span className="normal-case tracking-normal font-normal">(shown under the title)</span></span>
                            <input className={inputClass} value={collectionDescription} onChange={e => setCollectionDescription(e.target.value)} placeholder="Teams featured by the creator of Showdown Bot." />
                        </label>
                    )}

                    <label className="flex flex-col gap-1">
                        <span className={FIELD_LABEL_CLASS}>Subtitle <span className="normal-case tracking-normal font-normal">(shown on the tile)</span></span>
                        <input className={inputClass} value={subtitle} onChange={e => setSubtitle(e.target.value)} placeholder="1996 World Champions" />
                    </label>
                    <label className="flex flex-col gap-1">
                        <span className={FIELD_LABEL_CLASS}>Credit</span>
                        <input className={inputClass} value={credit} onChange={e => setCredit(e.target.value)} placeholder="Built by Gary Quinn" />
                    </label>
                    <label className="flex flex-col gap-1">
                        <span className={FIELD_LABEL_CLASS}>Sort index <span className="normal-case tracking-normal font-normal">(lower shows first)</span></span>
                        <input className={inputClass} type="number" value={sortIndex} onChange={e => setSortIndex(e.target.value)} placeholder="0" />
                    </label>

                    {error && <p className="text-[12px] text-(--red)">{error}</p>}
                </div>
            )}
        </Modal>
    );
}

export default PublishToFeaturedModal;
