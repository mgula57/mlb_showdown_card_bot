import { IconBase, type IconBaseProps } from 'react-icons/lib';

/** The two-way player icon: a ball between two cycle arrows. Sized and colored like a `react-icons` icon. */
export function TwoWayIcon(props: IconBaseProps) {
    return (
        <IconBase viewBox="0 0 24 24" {...props}>
            <circle cx="12" cy="12" r="5" />
            <path d="M2.7 10.4A9.4 9.4 0 0 1 17.4 4.3M21.3 13.6A9.4 9.4 0 0 1 6.6 19.7" fill="none" strokeWidth="2.4" strokeLinecap="round" />
            <path d="M20.6 1.8 20 8.6 13.8 6.3ZM3.4 22.2 4 15.4 10.2 17.7Z" />
        </IconBase>
    );
}

export default TwoWayIcon;
