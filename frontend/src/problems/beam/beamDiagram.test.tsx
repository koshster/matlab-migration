import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import BeamDiagram from './BeamDiagram'

describe('BeamDiagram', () => {
  it('renders fallback when geometry has no beam_span', () => {
    render(<BeamDiagram geometry={{ schemaVersion: 1, elements: [] }} />)
    expect(screen.getByText(/no diagram to display/i)).toBeInTheDocument()
  })

  it('renders beam supports, loads, and omits V/M cards in reactions-only mode', () => {
    const geometry = {
      schemaVersion: 1,
      elements: [
        { element_type: 'beam_span', properties: { xMin: 0, xMax: 6, span: 6 } },
        { element_type: 'pin', properties: { x: 0, y: 0, label: 'A', rotation: 0 } },
        { element_type: 'roller', properties: { x: 6, y: 0, label: 'B', rotation: 0 } },
        {
          element_type: 'point_load',
          properties: { x: 3, y: 0, fx: 0, fy: -2, label: '2 kN' },
        },
        {
          element_type: 'distributed_load',
          properties: {
            x1: 0,
            x2: 4,
            w: 1,
            wSigned: 1,
            order: 0,
            slope: 0,
            direction: 'down',
            label: '1 kN/m',
          },
        },
      ],
    }

    render(<BeamDiagram geometry={geometry} />)
    expect(screen.getByRole('img', { name: /beam loading diagram/i })).toBeInTheDocument()
    expect(screen.queryByTestId('vm-choice-A')).not.toBeInTheDocument()
  })

  it('renders V/M choice cards when vm_choices are provided', () => {
    const geometry = {
      schemaVersion: 1,
      elements: [
        { element_type: 'beam_span', properties: { xMin: 0, xMax: 4, span: 4 } },
        { element_type: 'fixed_wall', properties: { x: 0, y: 0, label: 'A', rotation: 0 } },
        {
          element_type: 'vm_choices',
          properties: {
            choices: [
              { id: 'A', x: [0, 2, 4], v: [2, 2, 0], m: [-4, -2, 0] },
              { id: 'B', x: [0, 2, 4], v: [-2, -2, 0], m: [4, 2, 0] },
            ],
          },
        },
      ],
    }

    render(<BeamDiagram geometry={geometry} />)
    expect(screen.getByTestId('vm-choice-A')).toBeInTheDocument()
    expect(screen.getByTestId('vm-choice-B')).toBeInTheDocument()
  })
})
