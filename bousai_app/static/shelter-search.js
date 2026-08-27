document.addEventListener('DOMContentLoaded', () => {
  const page = document.querySelector('#shelterPage');
  if (!page) return;
  const shelters = window.shelters;
  const map = L.map('shelterMap').setView([40.8244, 140.74], 12);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '&copy; OpenStreetMap contributors' }).addTo(map);
  const cards = [...page.querySelectorAll('.shelter-result-card')];
  const markers = new Map();
  let origin = null;
  let originMarker = null;
  let routeLine = null;
  let selected = null;
  let routeRequestId = 0;
  const originStorageKey = 'bousai:registered-origin:v1';

  const pointOf = shelter => [Number(shelter.lat), Number(shelter.lng)];
  const formatDistance = meters => `${(meters / 1000).toFixed(1)} km`;
  const distanceBetween = (first, second) => {
    const earthRadius = 6371000;
    const toRadians = degrees => degrees * Math.PI / 180;
    const latitudeDelta = toRadians(second[0] - first[0]);
    const longitudeDelta = toRadians(second[1] - first[1]);
    const latitude = toRadians(first[0]);
    const otherLatitude = toRadians(second[0]);
    const value = Math.sin(latitudeDelta / 2) ** 2 + Math.cos(latitude) * Math.cos(otherLatitude) * Math.sin(longitudeDelta / 2) ** 2;
    return earthRadius * 2 * Math.atan2(Math.sqrt(value), Math.sqrt(1 - value));
  };
  const setStatus = message => { page.querySelector('#originStatus').textContent = message; };
  const saveOrigin = address => {
    try { localStorage.setItem(originStorageKey, JSON.stringify({ address, lat: origin[0], lng: origin[1] })); } catch (error) { }
  };
  const loadOrigin = () => {
    try {
      const saved = JSON.parse(localStorage.getItem(originStorageKey) || 'null');
      if (saved && saved.address && Number.isFinite(saved.lat) && Number.isFinite(saved.lng)) return saved;
    } catch (error) { }
    return null;
  };
  const removeSavedOrigin = () => {
    try { localStorage.removeItem(originStorageKey); } catch (error) { }
  };
  const markerIcon = (className, html) => L.divIcon({ className, html, iconSize: [38, 38], iconAnchor: [19, 19] });
  const popupContent = shelter => `<strong>${shelter.name}</strong><p>${shelter.address}</p><p data-popup-route>出発地を設定すると実走行距離と所要時間を表示します</p><button type="button" data-popup-shelter="${shelter.id}">この避難所を選択</button>`;

  const setPinVisibility = () => {
    markers.forEach((marker, id) => {
      const visible = !selected || String(selected.id) === id;
      marker.setOpacity(visible ? 1 : 0);
    });
  };

  const renderMarkers = () => {
    shelters.forEach(shelter => {
      const marker = L.marker(pointOf(shelter)).bindPopup(popupContent(shelter)).addTo(map);
      marker.on('click', () => selectShelter(shelter.id));
      marker.on('popupopen', () => {
        const button = document.querySelector(`[data-popup-shelter="${shelter.id}"]`);
        if (button) button.addEventListener('click', () => selectShelter(shelter.id));
      });
      markers.set(String(shelter.id), marker);
    });
    map.fitBounds(L.featureGroup([...markers.values()]).getBounds(), { padding: [24, 24] });
  };

  const showOrigin = (lat, lng, label) => {
    origin = [lat, lng];
    if (originMarker) originMarker.remove();
    originMarker = L.marker(origin, { icon: markerIcon('origin-marker', '⌂') }).addTo(map).bindTooltip(label);
    setStatus(label);
    sortByDistance();
    if (selected) requestRoute(selected);
  };

  const updateDistanceSummaries = () => {
    if (!origin) return;
    const mode = page.querySelector('input[name="travelMode"]:checked').value;
    cards.forEach(card => {
      const shelter = shelters.find(item => String(item.id) === card.dataset.shelterId);
      const meters = distanceBetween(origin, pointOf(shelter));
      const minutes = Math.max(1, Math.ceil(meters / (mode === 'driving' ? 500 : 80)));
      const modeLabel = mode === 'driving' ? '車' : '徒歩';
      card.querySelector('[data-route-summary]').textContent = `距離：${formatDistance(meters)} / 所要時間：${modeLabel}${minutes}分`;
    });
  };

  function sortByDistance() {
    if (!origin) return;
    cards.sort((first, second) => {
      const firstShelter = shelters.find(item => String(item.id) === first.dataset.shelterId);
      const secondShelter = shelters.find(item => String(item.id) === second.dataset.shelterId);
      return distanceBetween(origin, pointOf(firstShelter)) - distanceBetween(origin, pointOf(secondShelter));
    });
    const grid = page.querySelector('#shelterGrid');
    cards.forEach(card => grid.append(card));
    updateDistanceSummaries();
    filter();
  }

  const requestRoute = async shelter => {
    if (!origin) {
      page.querySelector(`[data-shelter-id="${shelter.id}"] [data-route-summary]`).textContent = '出発地を登録すると距離と所要時間を表示します';
      return;
    }
    const requestId = ++routeRequestId;
    const mode = page.querySelector('input[name="travelMode"]:checked').value;
    const modeLabel = mode === 'driving' ? '車' : '徒歩';
    const profile = mode === 'driving' ? 'driving' : 'foot';
    const target = pointOf(shelter);
    const response = await fetch(`https://router.project-osrm.org/route/v1/${profile}/${origin[1]},${origin[0]};${target[1]},${target[0]}?overview=full&geometries=geojson&alternatives=false`);
    if (!response.ok) throw new Error('route');
    const route = (await response.json()).routes?.[0];
    if (!route) throw new Error('route');
    if (requestId !== routeRequestId) return;
    if (routeLine) routeLine.remove();
    routeLine = L.geoJSON(route.geometry, { style: { color: '#d94b3d', weight: 6 } }).addTo(map);
    const metersPerMinute = mode === 'driving' ? 500 : 80;
    const durationMinutes = Math.max(1, Math.ceil(route.distance / metersPerMinute));
    const summary = `実走行距離：${formatDistance(route.distance)} / 所要時間：${modeLabel}${durationMinutes}分`;
    page.querySelector(`[data-shelter-id="${shelter.id}"] [data-route-summary]`).textContent = summary;
    const popupSummary = document.querySelector(`[data-popup-shelter="${shelter.id}"]`)?.parentElement.querySelector('[data-popup-route]');
    if (popupSummary) popupSummary.textContent = summary;
    page.querySelector('#clearRoute').disabled = false;
    map.fitBounds(routeLine.getBounds(), { padding: [30, 30] });
  };

  function selectShelter(id) {
    const shelter = shelters.find(item => String(item.id) === String(id));
    if (!shelter) return;
    selected = shelter;
    setPinVisibility();
    const marker = markers.get(String(id));
    if (marker) marker.openPopup();
    requestRoute(shelter).catch(() => {
      page.querySelector(`[data-shelter-id="${id}"] [data-route-summary]`).textContent = 'ルートを取得できません。しばらくしてから再試行してください';
    });
  }

  const filter = () => {
    const query = page.querySelector('#shelterFilter').value.normalize('NFKC').toLocaleLowerCase();
    const maxDistance = Number(page.querySelector('#distanceFilter').value) * 1000;
    const selectedDisasters = [...page.querySelectorAll('input[name="filter-disaster"]:checked')].map(input => input.value);
    const needsUnlock = page.querySelector('input[name="filter-unlock"]').checked;
    const needsDesignated = page.querySelector('input[name="filter-designated"]').checked;
    const visibleMarkers = [];
    cards.forEach(card => {
      const disasters = JSON.parse(card.dataset.disasters || '{}');
      const shelter = shelters.find(item => String(item.id) === card.dataset.shelterId);
      const withinDistance = !origin || distanceBetween(origin, pointOf(shelter)) <= maxDistance;
      const match = card.dataset.name.normalize('NFKC').includes(query) &&
        withinDistance &&
        (!selectedDisasters.length || selectedDisasters.every(disaster => disasters[disaster] !== '×')) &&
        (!needsUnlock || card.dataset.unlock === '要') &&
        (!needsDesignated || ['○', '▲', '福祉'].includes(card.dataset.designated));
      card.style.display = match ? '' : 'none';
      const marker = markers.get(card.dataset.shelterId);
      if (!marker) return;
      if (match && (!selected || String(selected.id) === card.dataset.shelterId)) visibleMarkers.push(marker);
      marker.setOpacity(match && (!selected || String(selected.id) === card.dataset.shelterId) ? 1 : 0);
    });
    page.querySelector('#emptyResults').hidden = cards.some(card => card.style.display !== 'none');
    if (visibleMarkers.length) map.fitBounds(L.featureGroup(visibleMarkers).getBounds(), { padding: [24, 24] });
  };

  const clearRoute = () => {
    routeRequestId += 1;
    if (routeLine) routeLine.remove();
    routeLine = null;
    selected = null;
    page.querySelectorAll('[data-route-summary]').forEach(element => { element.textContent = '避難所を選択すると距離と所要時間を表示します'; });
    page.querySelector('#clearRoute').disabled = true;
    setPinVisibility();
    filter();
  };

  renderMarkers();
  page.querySelector('#shelterFilter').addEventListener('input', filter);
  page.querySelector('#distanceFilter').addEventListener('input', event => {
    page.querySelector('#distanceValue').value = `現在地から ${event.target.value} km 以内`;
    filter();
  });
  page.querySelectorAll('.checklist-filter input').forEach(input => input.addEventListener('change', filter));
  page.querySelectorAll('[data-select-shelter]').forEach(button => button.addEventListener('click', () => selectShelter(button.dataset.selectShelter)));
  page.querySelectorAll('input[name="travelMode"]').forEach(input => input.addEventListener('change', () => { updateDistanceSummaries(); if (selected) requestRoute(selected).catch(() => {}); }));
  page.querySelector('#clearRoute').addEventListener('click', clearRoute);
  page.querySelector('#saveAddress').addEventListener('click', async () => {
    const address = page.querySelector('#addressInput').value.trim();
    if (!address) return;
    try {
      const response = await fetch(`https://msearch.gsi.go.jp/address-search/AddressSearch?q=${encodeURIComponent(address)}`);
      const result = (await response.json())[0];
      if (!result) throw new Error('geocode');
      const [lng, lat] = result.geometry.coordinates;
      page.querySelector('#addressInput').value = address;
      showOrigin(lat, lng, '登録住所を出発地として使用中');
      saveOrigin(address);
    } catch (error) { setStatus('住所から位置を取得できません'); }
  });
  page.querySelector('#useLocation').addEventListener('click', () => navigator.geolocation?.getCurrentPosition(
    position => showOrigin(position.coords.latitude, position.coords.longitude, '現在地を使用中'),
    () => setStatus('現在地を取得できませんでした')
  ));
  page.querySelector('#clearOrigin').addEventListener('click', () => {
    page.querySelector('#addressInput').value = '';
    removeSavedOrigin();
    if (originMarker) originMarker.remove();
    originMarker = null;
    origin = null;
    clearRoute();
    setStatus('GPS（現在地）を取得中です');
    navigator.geolocation?.getCurrentPosition(
      position => showOrigin(position.coords.latitude, position.coords.longitude, '現在地を使用中'),
      () => setStatus('現在地を取得できませんでした')
    );
  });
  const savedOrigin = loadOrigin();
  if (savedOrigin) {
    page.querySelector('#addressInput').value = savedOrigin.address;
    showOrigin(savedOrigin.lat, savedOrigin.lng, '登録済みの住所を使用中');
  } else {
    navigator.geolocation?.getCurrentPosition(
      position => showOrigin(position.coords.latitude, position.coords.longitude, '現在地を使用中'),
      () => setStatus('現在地または自宅住所を設定してください')
    );
  }
});