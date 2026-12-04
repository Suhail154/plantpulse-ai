# PlantPulse AI Frontend

React + TypeScript + Vite interface for the PlantPulse AI FastAPI backend.

## Local development

```bash
cp .env.example .env
npm install
npm run dev
```

Set `VITE_API_URL` to the backend API root, for example `http://localhost:8000/api/v1`.

## Implemented screens

- Sign in and development factory registration
- Operations overview
- Equipment register and equipment detail
- Sensor creation, stored telemetry trend (select one sensor/unit), and CSV telemetry upload
- Anomaly analysis and acknowledgement
- Preventive maintenance plan creation and activation controls
- Work orders, knowledge documents and cited assistant responses
- In-app notifications

- Factory team directory and engineer/technician account creation (factory admin)
- Gateway last-known status view
- Factory audit log filters and authenticated CSV export (factory admin)
- Factory SLA policy configuration (factory admin)
- Parts inventory, stock adjustments, reorder alerts, supplier directory and purchase-order receipt workflow

The UI displays API-backed readings and records. The overview's weekly activity sparkline is sample presentation data and is labelled accordingly. No UI feature sends control commands to industrial equipment.

- Work-order cost panel: spare-part reservations, consumption, technician labor entries and cost breakdowns
