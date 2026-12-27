import FormEnabler from '../customs/FormEnabler';

type CpuFillFieldProps = {
    isEnabled: boolean;
    onChange: (isEnabled: boolean) => void;
    isDisabled?: boolean;
};

/** Whether CPU teams take the seats nobody joined, for the New league form and the commissioner's Members tab. */
export function CpuFillField({ isEnabled, onChange, isDisabled = false }: CpuFillFieldProps) {
    return (
        <FormEnabler
            label="Fill empty seats with CPU teams"
            description="Seats stay open for people until the league starts, then CPU teams take the rest."
            isEnabled={isEnabled}
            onChange={wasEnabled => onChange(!wasEnabled)}
            isDisabled={isDisabled}
        />
    );
}
