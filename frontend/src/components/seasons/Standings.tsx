import { Fragment } from "react";
import ReactCountryFlag from "react-country-flag";

import { type Standings, type Team } from '../../api/mlbAPI';
import { countryCodeForTeam } from "../../functions/flags";
import { getContrastTextColor } from "../../functions/colors";

import { Eyebrow } from '../shared/Eyebrow';
import { CAPS_LABEL_CLASS } from '../shared/fieldStyles';
import { ManagerName } from '../shared/ManagerName';
type StandingsProps = {
	standingsEntries: [string, Standings[]][];
	selectedSportId?: number;
	selectedTeamId?: number | null;
	onTeamSelect?: (team: Team) => void;
	isLoading?: boolean;
	/** Stretches each division to the full width instead of laying them out in columns, for a panel with just one. */
	fullWidth?: boolean;
};

const formatGamesBack = (gamesBack?: string): string => {
	if (!gamesBack || gamesBack === '-') {
		return '--';
	}
	return gamesBack;
};

export function StandingsSkeleton() {
	return (
		<div className="grid grid-cols-[repeat(auto-fill,minmax(300px,1fr))] gap-4 sm:mt-0 animate-pulse">
			{Array.from({ length: 4 }).map((_, cardIndex) => (
				<div key={cardIndex} className="rounded-card border border-(--divider) bg-(--background-secondary) p-3">
					<div className="h-3.5 w-28 rounded-plate bg-(--background-tertiary) mb-3" />
					<div className="space-y-1.5">
						{Array.from({ length: 5 }).map((_, rowIndex) => (
							<div key={rowIndex} className="h-9 rounded-card bg-(--background-quaternary)" />
						))}
					</div>
				</div>
			))}
		</div>
	);
}

export default function Standings({ standingsEntries, selectedSportId, selectedTeamId, onTeamSelect, isLoading, fullWidth = false }: StandingsProps) {

	// Flatten leagues into a single list of divisions, each rendered as its own card
	const divisionStandings = standingsEntries.flatMap(([leagueAbbreviation, leagueStandings]) =>
		leagueStandings.map((standing) => ({ leagueAbbreviation, standing }))
	);

	if (isLoading && divisionStandings.length === 0) {
		return <StandingsSkeleton />;
	}

	// Managers need room beside the abbreviation: wider cards, tighter number columns
	const hasManagers = divisionStandings.some(({ standing }) => standing.team_records?.some(record => record.manager));

	const columns = fullWidth ? 'grid-cols-1'
		: hasManagers ? 'grid-cols-[repeat(auto-fill,minmax(min(100%,360px),1fr))]'
		: 'grid-cols-[repeat(auto-fill,minmax(300px,1fr))]';

	return (
		<div className={`grid gap-4 sm:mt-0 ${columns}`}>
			{divisionStandings.map(({ leagueAbbreviation, standing }, index) => {
				const showPoints = standing.team_records?.[0]?.showdown_points !== undefined;
				const title = standing.division?.name_short || standing.division?.name || leagueAbbreviation;
				const rowTemplate = hasManagers
					? (showPoints ? "grid-cols-[minmax(0,1fr)_4.25rem_2.25rem_2.75rem]" : "grid-cols-[minmax(0,1fr)_4.25rem_2.25rem]")
					: (showPoints ? "grid-cols-[minmax(0,1fr)_4.5rem_3rem_3.5rem]" : "grid-cols-[minmax(0,1fr)_4.5rem_3rem]");
				return (
					<div key={`${leagueAbbreviation}-${index}`} className="rounded-card border border-(--divider) bg-(--background-secondary) p-3">
						<Eyebrow className="px-1 pb-2">
							{title}
						</Eyebrow>

						{/* Column headers */}
						<div className={`grid ${rowTemplate} gap-x-2 px-3 pb-1.5 ${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>
							<span>Team</span>
							<span className="text-center">Record</span>
							<span className="text-right">GB</span>
							{showPoints && <span className="text-right">Pts</span>}
						</div>

						{/* Team bars */}
						<div className="space-y-1.5">
							{standing.team_records?.map((record, index) => {
								const isoCountryCode = countryCodeForTeam(selectedSportId || 0, record.team.abbreviation || record.team.name);
								const backgroundColor = record.team.primary_color || "var(--background-quaternary)";
								const isSelected = selectedTeamId != null && record.team.id === selectedTeamId;
								const showCutline = standing.wildCardCutLine != null && index === standing.wildCardCutLine;
								return (
									<Fragment key={record.team.id}>
									{showCutline && (
										<div className={`flex items-center gap-2 px-1 py-0.5 ${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>
											<span className="h-px flex-1 bg-(--divider)" />
											Wild Card cutoff
											<span className="h-px flex-1 bg-(--divider)" />
										</div>
									)}
									<div
										onClick={() => onTeamSelect?.(record.team)}
										title="View team roster below"
										className={`
											grid ${rowTemplate} gap-x-2 items-center
											rounded-control border border-(--field-ink)/70 px-3 py-2
											${onTeamSelect ? 'cursor-pointer transition-[filter] hover:brightness-60' : ''}
											${isSelected ? 'ring-2 ring-(--text-primary)' : ''}
										`}
										style={{
											backgroundColor,
											color: getContrastTextColor(backgroundColor),
										}}
									>
										<span className="flex items-center gap-1.5 min-w-0">
											{isoCountryCode && (
												<ReactCountryFlag
													countryCode={isoCountryCode}
													svg
													style={{
														width: '1.1em',
														height: '1.1em',
													}}
												/>
											)}
											<span className={`font-display-upright uppercase truncate ${record.manager ? 'shrink-0' : ''}`}>{record.team.abbreviation || record.team.name}</span>
											<ManagerName manager={record.manager} onField />
										</span>
										<span className="text-center font-bold tabular-nums whitespace-nowrap">
											{record.league_record.wins}-{record.league_record.losses}
										</span>
										<span className="text-right font-bold tabular-nums">
											{formatGamesBack(record.games_back)}
										</span>
										{showPoints && (
											<span className="text-right font-bold tabular-nums">
												{record.showdown_points != null ? record.showdown_points : '-'}
											</span>
										)}
									</div>
									</Fragment>
								);
							})}
						</div>
					</div>
				);
			})}
		</div>
	);
}
