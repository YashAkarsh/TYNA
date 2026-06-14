import React, { useMemo } from 'react';

function polarToCartesian(centerX, centerY, radius, angleInDegrees) {
    const angleInRadians = (angleInDegrees - 90) * Math.PI / 180.0;
    return {
        x: centerX + (radius * Math.cos(angleInRadians)),
        y: centerY + (radius * Math.sin(angleInRadians))
    };
}

function createTextArcData(x, y, radius, startAngle, endAngle) {
    const midAngle = (startAngle + endAngle) / 2;
    const normalized = ((midAngle % 360) + 360) % 360;
    const isBottom = normalized > 90 && normalized < 270;

    let drawStart, drawEnd, sweepFlag;
    if (isBottom) {
        drawStart = endAngle; drawEnd = startAngle; sweepFlag = 0;
    } else {
        drawStart = startAngle; drawEnd = endAngle; sweepFlag = 1;
    }

    const start = polarToCartesian(400, 400, radius, drawStart);
    const end   = polarToCartesian(400, 400, radius, drawEnd);
    const largeArcFlag = Math.abs(endAngle - startAngle) > 180 ? 1 : 0;

    return ["M", start.x, start.y, "A", radius, radius, 0, largeArcFlag, sweepFlag, end.x, end.y].join(" ");
}

const finalSegments = [
    { id: 'CUSTOM',   label: 'CUSTOM',        a1: 15,  a2: 105, color: 'var(--lime)', glow: 'glow-lime', ring: 'inner' },
    { id: 'P_INFO',   label: 'PERSONAL INFO', a1: 125, a2: 225, color: 'var(--lime)', glow: 'glow-lime', ring: 'inner' },
    { id: 'PROGRAMS', label: 'PROGRAMS',       a1: 255, a2: 345, color: 'var(--lime)', glow: 'glow-lime', ring: 'inner' },
    { id: 'SETTINGS', label: 'SETTINGS',       a1: 20,  a2: 110, color: 'var(--cyan)', glow: 'glow-cyan', ring: 'outer' },
    { id: 'LOCK',     label: 'LOCK',           a1: 120, a2: 240, color: 'var(--cyan)', glow: 'glow-cyan', ring: 'outer' },
    { id: 'EXIT',     label: 'EXIT',           a1: 250, a2: 340, color: 'var(--red)',  glow: 'glow-red',  ring: 'outer' },
];

const innerR = 90, innerStrokeWidth = 20;
const outerR = 155, outerStrokeWidth = 20;

export default function ArcUI({ isWindowLocked, isSessionActive, onCenterClick, onToggleLock, onExit, onSettings }) {
    
    const renderSegment = (seg) => {
        const r = seg.ring === 'inner' ? innerR : outerR;
        const strokeWidth = seg.ring === 'inner' ? innerStrokeWidth : outerStrokeWidth;
        const arcPathData = createTextArcData(400, 400, r, seg.a1, seg.a2);
        const pathId = `arcPath-${seg.id}`;
        
        let groupClass = seg.filler ? 'btn-filler' : 'btn-group';
        if (seg.id === 'SETTINGS' || seg.id === 'LOCK' || seg.color === 'var(--lime)') {
            groupClass += ' dim-inactive';
        }

        if (seg.id === 'LOCK' && isWindowLocked) {
           groupClass += ' is-toggled';
        }
        
        const pathClass = `btn-path ${seg.glow} ${seg.id === 'LOCK' && isWindowLocked ? 'glow-cyan-active' : ''}`;
        
        const handleClick = (e) => {
            if (seg.id === 'LOCK') {
                onToggleLock();
            } else if (seg.id === 'EXIT') {
                onExit(e);
            } else if (seg.id === 'SETTINGS' && onSettings) {
                onSettings(e);
            }
        };

        return (
            <React.Fragment key={seg.id}>
                <defs>
                    <path id={pathId} d={arcPathData} />
                </defs>
                <g id={seg.id} className={groupClass} style={{ '--base-stroke': `${strokeWidth}px` }} onClick={handleClick}>
                    <path
                        d={arcPathData}
                        fill="none"
                        stroke={seg.color}
                        strokeWidth={strokeWidth}
                        strokeLinecap="butt"
                        className={pathClass}
                    />
                    {!seg.filler && (
                        <text
                            className="btn-text"
                            textAnchor="middle"
                            dominantBaseline="central"
                            style={{ fontSize: seg.ring === 'inner' ? '11px' : '13px' }}
                        >
                            <textPath href={`#${pathId}`} startOffset="50%">
                                {seg.label}
                            </textPath>
                        </text>
                    )}
                </g>
            </React.Fragment>
        );
    };

    return (
        <svg id="arc-svg" viewBox="210 210 380 380">
            <defs id="svg-defs">
                <radialGradient id="center-glow-rad" cx="50%" cy="50%" r="50%">
                    <stop offset="0%" stopColor="var(--cyan)" stopOpacity="0.35" />
                    <stop offset="100%" stopColor="var(--cyan)" stopOpacity="0" />
                </radialGradient>
            </defs>

            {/* Invisible backdrop for drag on Windows transparent windows */}
            <circle cx="400" cy="400" r="190" fill="rgba(0,0,0,0.01)" />

            {/* Spinning inner ring */}
            <g className="spin-layer">
                <circle cx="400" cy="400" r="45" fill="none" stroke="var(--cyan)" strokeWidth="1.5" className="glow-cyan-static breathe" opacity="0.6"/>
            </g>

            {/* Static solid rings with gentle breath */}
            <circle cx="400" cy="400" r="52" fill="none" stroke="var(--cyan)" strokeWidth="1.5" className="glow-cyan-static breathe-offset" opacity="0.8"/>

            {/* Dashed ring counter-rotates */}
            <g className="spin-ccw-layer">
                <circle cx="400" cy="400" r="62" fill="none" stroke="var(--cyan)" strokeWidth="5" strokeDasharray="15 10" className="glow-cyan-static" opacity="0.5"/>
            </g>

            <circle cx="400" cy="400" r="70" fill="none" stroke="var(--cyan)" strokeWidth="1" className="glow-cyan-static breathe" opacity="0.7"/>

            <g id="inner-ring-group">
                {finalSegments.filter(s => s.ring === 'inner').map(renderSegment)}
            </g>

            <circle cx="400" cy="400" r="110" fill="none" stroke="var(--cyan)" strokeWidth="2" className="glow-cyan-static breathe-offset" opacity="0.7"/>

            {/* Segmented ring with slow rotation */}
            <g className="spin-seg">
                <circle cx="400" cy="400" r="125" fill="none" stroke="var(--cyan)" strokeWidth="15"
                        strokeDasharray="150 210 320 1000" className="glow-cyan-static" opacity="0.7"/>
            </g>

            {/* Outer boundary with very slow rotation */}
            <g className="spin-outer">
                <circle cx="400" cy="400" r="138" fill="none" stroke="var(--cyan)" strokeWidth="1.5" className="glow-cyan-static" opacity="0.9"/>
            </g>

            <g id="outer-ring-group">
                {finalSegments.filter(s => s.ring === 'outer').map(renderSegment)}
            </g>

            {/* Center Area */}
            <circle id="center-hit-area" cx="400" cy="400" r="68" onClick={onCenterClick}/>

            <circle cx="400" cy="400" r="45" fill="url(#center-glow-rad)" className="breathe" style={{pointerEvents: 'none'}}/>

            {/* Hover overlay via CSS (using adjacent sibling selectors or keeping it JS) */}
            <g id="center-hover-overlay" className="visible-on-hover">
                <circle cx="400" cy="400" r="40" fill="rgba(0,0,0,0.25)"/>
                <circle cx="400" cy="400" r="40" fill="none" stroke="var(--cyan)" strokeWidth="1" opacity="0.4"/>
            </g>

            <text x="400" y="394" className={`center-text glow-cyan-static center-pulse ${isSessionActive ? 'session-active' : ''}`} style={{pointerEvents: 'none'}}>
                {isSessionActive ? 'listening' : 'T.Y.N.A'}
            </text>
            <path d="M 383 408 L 423 408 L 413 416 L 393 416 Z" fill="var(--cyan)" className={`glow-cyan-static center-pulse ${isSessionActive ? 'session-active' : ''}`} style={{pointerEvents: 'none'}}/>
        </svg>
    );
}
