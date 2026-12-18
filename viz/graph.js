const palette = ["#4239a6", "#006755", "#99500d", "#aa3454", "#1766a2", "#70408d", "#49631c", "#714b41"];
const edges = claims.filter(row => entityById.has(row.subject_id) && entityById.has(row.object_id));
const adjacent = new Map();
for (const edge of edges) {
  for (const id of new Set([edge.subject_id, edge.object_id])) {
    if (!adjacent.has(id)) adjacent.set(id, []);
    adjacent.get(id).push(edge);
  }
}
const colorByClass = new Map(classes.map((cls, i) => [cls.class_id, palette[i % palette.length]]));
const colorOf = id => colorByClass.get(id) ?? palette[0];
const byDegree = (left, right) => (adjacent.get(right.entity_id)?.length ?? 0) - (adjacent.get(left.entity_id)?.length ?? 0)
  || left.label.localeCompare(right.label, "ko");
const graphSearch = new Map(entities.map(entity => [entity.entity_id, norm([
  entity.entity_id, entity.label, labelClass(entity.class_id),
  ...(aliasesByEntity.get(entity.entity_id) ?? []).map(row => row.alias),
].join(" "))]));
const graphState = {classId: "", hops: 1};
const nodeLimit = 60;
const edgeLimit = 150;

function network(focus, classId, hops) {
  const accepts = id => !classId || entityById.get(id)?.class_id === classId || id === focus?.entity_id;
  const distances = new Map();
  if (focus) {
    distances.set(focus.entity_id, 0);
    let frontier = [focus.entity_id];
    for (let depth = 1; depth <= hops && frontier.length; depth++) {
      const next = [];
      for (const id of frontier) {
        for (const edge of adjacent.get(id) ?? []) {
          const neighbor = edge.subject_id === id ? edge.object_id : edge.subject_id;
          if (!distances.has(neighbor) && accepts(neighbor)) {
            distances.set(neighbor, depth);
            next.push(neighbor);
          }
        }
      }
      frontier = next;
    }
  } else {
    for (const entity of entities) if (accepts(entity.entity_id)) distances.set(entity.entity_id, 0);
  }
  const nodes = [...distances.keys()].map(id => entityById.get(id)).sort((a, b) =>
    distances.get(a.entity_id) - distances.get(b.entity_id) || byDegree(a, b));
  const shown = nodes.slice(0, nodeLimit);
  const allowed = new Set(shown.map(entity => entity.entity_id));
  const visibleEdges = edges.filter(edge => allowed.has(edge.subject_id) && allowed.has(edge.object_id));
  visibleEdges.sort((a, b) => {
    if (!focus) return 0;
    const distance = edge => Math.min(distances.get(edge.subject_id), distances.get(edge.object_id));
    return distance(a) - distance(b);
  });
  return {shown, links: visibleEdges.slice(0, edgeLimit), distances, total: nodes.length, edgeTotal: visibleEdges.length};
}

function drawNetwork(model, focus) {
  if (!model.shown.length) return empty("그래프 범위에 엔티티가 없습니다.");
  const nodeWidth = 150;
  const nodeHeight = 39;
  const gapX = 43;
  const gapY = 16;
  const laneLength = 6;
  const lanes = [];
  for (const groupNodes of group(model.shown, entity => model.distances.get(entity.entity_id)).values()) {
    for (let i = 0; i < groupNodes.length; i += laneLength) lanes.push(groupNodes.slice(i, i + laneLength));
  }
  const width = Math.max(410, lanes.length * (nodeWidth + gapX) + gapX);
  const height = Math.max(310, Math.max(...lanes.map(lane => lane.length)) * (nodeHeight + gapY) + gapY + 30);
  const stage = el("div", "network-stage");
  stage.style.width = width + "px";
  stage.style.height = height + "px";
  const canvas = el("canvas", "network-lines");
  canvas.setAttribute("aria-hidden", "true");
  const scale = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = width * scale;
  canvas.height = height * scale;
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";
  const ctx = canvas.getContext("2d");
  const positions = new Map();
  stage.append(canvas);
  lanes.forEach((lane, laneIndex) => lane.forEach((entity, i) => {
    const x = gapX + laneIndex * (nodeWidth + gapX);
    const y = (height - ((lane.length - 1) * (nodeHeight + gapY) + nodeHeight)) / 2 + i * (nodeHeight + gapY);
    positions.set(entity.entity_id, [x, y]);
    const node = link(entity.label, "graph", entity.entity_id);
    node.className = "network-node";
    node.style.cssText = "left:" + x + "px;top:" + y + "px;width:" + nodeWidth +
      "px;height:" + nodeHeight + "px;--class-tone:" + colorOf(entity.class_id);
    node.title = entity.label + " · " + labelClass(entity.class_id);
    if (focus?.entity_id === entity.entity_id) node.setAttribute("aria-current", "true");
    stage.append(node);
  }));

  if (ctx) {
    ctx.scale(scale, scale);
    for (const edge of model.links) {
      const [fromX, fromY] = positions.get(edge.subject_id);
      const [toX, toY] = positions.get(edge.object_id);
      const forward = toX > fromX;
      const sameLane = toX === fromX;
      const start = fromX + (forward || sameLane ? nodeWidth : 0);
      const end = toX + (forward ? 0 : sameLane ? nodeWidth : 0);
      const y1 = fromY + nodeHeight / 2;
      const y2 = toY + nodeHeight / 2;
      const highlighted = focus?.entity_id === edge.subject_id || focus?.entity_id === edge.object_id;
      const bend = sameLane ? 35 : Math.min(85, (Math.abs(end - start) + 15) / 2);
      const c1 = start + bend * (forward || sameLane ? 1 : -1);
      const c2 = end + bend * (forward ? -1 : 1);
      const loop = edge.subject_id === edge.object_id;
      ctx.beginPath();
      ctx.strokeStyle = edge.status === "CONFLICT" ? "#b54156" : highlighted ? "#7467bd" : "#9fa9bc";
      ctx.fillStyle = ctx.strokeStyle;
      ctx.lineWidth = highlighted ? 1.6 : 1;
      ctx.setLineDash(edge.status === "SUPERSEDED" ? [4, 4] : []);
      ctx.moveTo(start, loop ? y1 - 9 : y1);
      ctx.bezierCurveTo(c1, loop ? y1 - 30 : y1, c2, loop ? y2 + 30 : y2, end, loop ? y2 + 9 : y2);
      ctx.stroke();
      const arrow = forward ? -1 : 1;
      const tipY = loop ? y2 + 9 : y2;
      ctx.beginPath();
      ctx.moveTo(end, tipY);
      ctx.lineTo(end + arrow * 7, tipY - 3);
      ctx.lineTo(end + arrow * 7, tipY + 3);
      ctx.fill();
    }
  }

  const viewport = el("div", "network-scroll", stage);
  viewport.tabIndex = 0;
  viewport.setAttribute("aria-label", "엔티티 관계도. 좌우로 스크롤할 수 있습니다.");
  return viewport;
}

function graph(entityId) {
  const focus = entityById.get(entityId);
  const scene = el("div");
  const matches = el("div");
  const toolbar = el("div", "toolbar", input("엔티티 검색", "엔티티 이름 또는 별칭", updateSearch),
    select("클래스 필터", [["", "전체 클래스"], ...classes.map(cls => [cls.class_id, cls.label_ko])], graphState.classId, value => {
      graphState.classId = value;
      updateNetwork();
      updateSearch();
    }),
    select("이웃 단계", [["1", "1단계 이웃"], ["2", "2단계 이웃"], ["3", "3단계 이웃"]], String(graphState.hops), value => {
      graphState.hops = Number(value);
      updateNetwork();
    }));
  const search = toolbar.querySelector("input");
  const hops = toolbar.querySelectorAll("select")[1];
  hops.disabled = !focus;
  if (focus) toolbar.append(link("전체 보기", "graph"));

  function updateSearch() {
    const query = norm(search.value).trim();
    if (!query) { matches.replaceChildren(); return; }
    const results = entities.filter(entity => (!graphState.classId || entity.class_id === graphState.classId)
      && graphSearch.get(entity.entity_id).includes(query));
    paged(matches, results, items => el("ul", "search-results",
      items.map(entity => el("li", "", link(entity.label, "graph", entity.entity_id), pill(labelClass(entity.class_id))))),
    {size: 8, blank: "검색 조건에 맞는 엔티티가 없습니다."});
  }

  function updateNetwork() {
    const model = network(focus, graphState.classId, graphState.hops);
    const legend = [...new Set(model.shown.map(entity => entity.class_id))].map(id => {
      const item = el("li", "", el("span", "class-dot"), labelClass(id));
      item.firstElementChild.style.background = colorOf(id);
      return item;
    });
    scene.replaceChildren(drawNetwork(model, focus),
      el("p", "metadata", number(model.shown.length) + " / " + number(model.total) + "개 엔티티 · "
        + number(model.links.length) + "개 관계"
        + (model.links.length < model.edgeTotal ? " / " + number(model.edgeTotal) + "개 중 일부" : "")
        + (model.shown.length < model.total ? " · 클래스 필터나 엔티티 검색으로 범위를 좁힐 수 있습니다." : "")),
      el("ul", "legend", legend));
  }

  updateNetwork();
  const networkPanel = panel("엔티티 관계도", toolbar, matches, scene);
  if (!focus) {
    content.append(networkPanel);
    if (entities.length) content.append(panel("엔티티 상세", empty("그래프나 검색 결과에서 엔티티를 선택하면 관련 사실과 원문 인용이 표시됩니다.")));
    return;
  }
  const facts = [...new Set([...(claimsBySubject.get(focus.entity_id) ?? []), ...(claimsByObject.get(focus.entity_id) ?? [])])];
  const factList = el("div");
  const aliases = (aliasesByEntity.get(focus.entity_id) ?? []).map(row => row.alias);
  const inspector = panel(focus.label,
    el("div", "inline", link(labelClass(focus.class_id), "ontology", focus.class_id), el("code", "", focus.entity_id)),
    focus.description && el("p", "", focus.description),
    aliases.length > 0 && el("p", "metadata", "별칭 · " + aliases.join(", ")),
    el("h3", "", "관련 사실 " + number(facts.length) + "건"), factList);
  content.append(el("div", "graph-split", networkPanel, inspector));
  paged(factList, facts, items => el("div", "", items.map(claim => claimCard(claim))), {size: 12, blank: "관련 사실이 아직 없습니다."});
}
