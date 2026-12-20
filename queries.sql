-- 01. Отбор. Очередь в заданном состоянии до указанной минуты, исключая границу.
SELECT id, opened_at
FROM ticket
WHERE state = :state AND opened_at < :before
ORDER BY opened_at, id;

-- 02. Отбор. Обращения конкретного подразделения по номеру.
SELECT id, subject, state
FROM ticket
WHERE dept_id = :dept
ORDER BY id;

-- 03. Соединение. Какая служба обратилась и к какой категории относится проблема?
SELECT t.id, d.name AS department, c.name AS category, t.subject
FROM ticket AS t
JOIN department AS d ON d.id = t.dept_id
JOIN category AS c ON c.id = t.category_id
WHERE t.id = :ticket;

-- 04. Соединение. Все заявки категории, включая те, где ещё нет исполнителя.
SELECT t.id, a.name AS agent
FROM ticket AS t LEFT JOIN agent AS a ON a.id = t.agent_id
WHERE t.category_id = :category
ORDER BY t.id;

-- 05. Соединение. Хронология. При одновременной регистрации и назначении new идёт первым.
SELECT t.id, e.state, e.happened_at, e.work_min
FROM ticket AS t JOIN event AS e ON e.ticket_id = t.id
WHERE t.id = :ticket
ORDER BY e.happened_at, CASE e.state WHEN 'new' THEN 1 WHEN 'active' THEN 2 ELSE 3 END;

-- 06. Группировка. Число незавершённых заявок в подразделениях, включая нули.
SELECT d.name AS department, COUNT(t.id) AS unfinished
FROM department AS d
LEFT JOIN ticket AS t ON t.dept_id = d.id AND t.state <> 'closed'
GROUP BY d.id, d.name
ORDER BY unfinished DESC, d.id;

-- 07. Группировка. Среднее по закрытым. Незавершённые и пустые категории видны отдельно.
SELECT c.name AS category, COUNT(e.ticket_id) AS closed,
       COUNT(t.id) - COUNT(e.ticket_id) AS unfinished,
       ROUND(AVG(ROUND((julianday(e.happened_at) - julianday(t.opened_at)) * 1440)), 2)
           AS avg_min
FROM category AS c
LEFT JOIN ticket AS t ON t.category_id = c.id
LEFT JOIN event AS e ON e.ticket_id = t.id AND e.state = 'closed'
GROUP BY c.id, c.name
ORDER BY c.id;

-- 08. Группировка. Сколько минут труда учтено у каждого специалиста при закрытии?
SELECT a.name AS agent, COUNT(e.ticket_id) AS closed, SUM(e.work_min) AS work_min
FROM agent AS a
LEFT JOIN ticket AS t ON t.agent_id = a.id
LEFT JOIN event AS e ON e.ticket_id = t.id AND e.state = 'closed'
GROUP BY a.id, a.name
ORDER BY a.id;

-- 09. Отрицание существования. Категории без обращений.
SELECT c.id, c.name
FROM category AS c
WHERE NOT EXISTS (SELECT 1 FROM ticket AS t WHERE t.category_id = c.id)
ORDER BY c.id;

-- 10. Существование. Специалисты, у которых есть хотя бы одна заявка в работе.
SELECT a.id, a.name
FROM agent AS a
WHERE EXISTS (SELECT 1 FROM ticket AS t WHERE t.agent_id = a.id AND t.state = 'active')
ORDER BY a.id;

-- 11. Изменение. Только внутри transition с проверкой исходного состояния.
UPDATE ticket SET state = :target, agent_id = :agent
WHERE id = :ticket AND state = :previous;

-- 12. Изменение. Запись события в той же транзакции.
INSERT INTO event(ticket_id, state, happened_at, work_min)
VALUES (:ticket, :target, :at, :work);
